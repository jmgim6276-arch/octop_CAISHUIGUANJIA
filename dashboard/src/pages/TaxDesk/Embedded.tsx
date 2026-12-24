import { useEffect, useRef, useState } from "react";
import { Alert, Button, Spin } from "antd";
import { useTranslation } from "react-i18next";
import { advisorApi, type SurfaceCommand } from "../../api/modules/taxAdvisor";
import styles from "./index.module.less";

type Host = Window & { __kxczAdvisorHostKey?: string };

// Preserve native form state while the user visits the connected customer view.
// Never pass a window handle, a customer record or a login token to the child.
export function Embedded({ visible }: { visible: boolean }) {
  const { t } = useTranslation();
  const target = useRef<HTMLDivElement>(null);
  const [error, setError] = useState(false);
  const [ready, setReady] = useState(false);
  const [attempt, retry] = useState(0);
  const showing = useRef(visible);
  const sync = useRef<() => void>(() => {});
  useEffect(() => {
    showing.current = visible;
    sync.current();
  }, [visible]);
  useEffect(() => {
    const element = target.current!;
    let sequence = 0,
      stopped = false,
      mounted = false,
      failed = false;
    let last = "",
      raf = 0;
    const lease = crypto.randomUUID();
    let queue = Promise.resolve();
    let key = "";
    const deadline = Date.now() + 10000;
    function send(op: SurfaceCommand["op"], bounds?: number[]) {
      const command = { op, bounds, lease, sequence: ++sequence };
      queue = queue
        .then(async () => {
          if ((stopped || failed) && op !== "close") return;
          await advisorApi.surface(key, command);
          if (op === "mount" && !stopped) setReady(true);
        })
        .catch(() => {
          if (!stopped && !failed) {
            failed = true;
            setError(true);
            if (mounted) send("close");
          }
        });
    }
    function update(heartbeat = false) {
      if (stopped || failed) return;
      key ||= (window as Host).__kxczAdvisorHostKey || "";
      if (!key) {
        if (Date.now() > deadline) {
          failed = true;
          setError(true);
        }
        return;
      }
      const rect = element.getBoundingClientRect();
      const w = window.innerWidth,
        h = window.innerHeight;
      const active =
        showing.current &&
        document.visibilityState !== "hidden" &&
        w > 0 &&
        h > 0 &&
        rect.width > 0 &&
        rect.height > 0 &&
        rect.top > 0 &&
        rect.top < h &&
        rect.left < w &&
        !document.querySelector(
          '.octop-modal-wrap:not([style*="display: none"]), .octop-drawer-open, .octop-dropdown:not(.octop-dropdown-hidden), .octop-popover:not(.octop-popover-hidden)',
        );
      if (!active) {
        if (mounted && (last || heartbeat)) send(last ? "hide" : "heartbeat");
        last = "";
        return;
      }
      const bounds = [
        Math.max(0, rect.left / w),
        rect.top / h,
        Math.min(1, rect.right / w),
        Math.min(1, rect.bottom / h),
      ];
      const current = bounds.join(",");
      if (current !== last) {
        send(mounted ? "place" : "mount", bounds);
        mounted = true;
        last = current;
      } else if (heartbeat) send("heartbeat");
    }
    function schedule() {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => update());
    }
    sync.current = schedule;
    const resize = new ResizeObserver(schedule);
    resize.observe(element);
    const overlays = new MutationObserver(schedule);
    overlays.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["class", "style"],
    });
    window.addEventListener("resize", schedule);
    document.addEventListener("visibilitychange", schedule);
    const wait = window.setInterval(() => {
      if (key || failed) window.clearInterval(wait);
      else update();
    }, 100);
    const pulse = window.setInterval(() => update(true), 3500);
    function dispose() {
      if (stopped) return;
      stopped = true;
      // Start before clearAuthToken removes the JWT. A delayed response for an
      // old lease cannot close the next account's surface.
      if (mounted && key) {
        void advisorApi
          .surface(key, { op: "close", lease, sequence: ++sequence })
          .catch(() => {});
      }
      window.clearInterval(wait);
      window.clearInterval(pulse);
      resize.disconnect();
      overlays.disconnect();
      window.removeEventListener("resize", schedule);
      document.removeEventListener("visibilitychange", schedule);
      window.removeEventListener("pagehide", dispose);
      window.removeEventListener("octop:auth-clearing", dispose);
      cancelAnimationFrame(raf);
      sync.current = () => {};
    }
    window.addEventListener("pagehide", dispose);
    window.addEventListener("octop:auth-clearing", dispose);
    schedule();
    return dispose;
  }, [attempt]);
  return (
    <div
      ref={target}
      className={styles.surface}
      hidden={!visible}
      data-testid="advisor-surface"
    >
      {error ? (
        <Alert
          type="warning"
          showIcon
          message={t("taxDesk.openFailed")}
          action={
            <Button
              onClick={() => {
                setError(false);
                setReady(false);
                retry((n) => n + 1);
              }}
            >
              {t("taxDesk.retry")}
            </Button>
          }
        />
      ) : (
        !ready && <Spin />
      )}
    </div>
  );
}
