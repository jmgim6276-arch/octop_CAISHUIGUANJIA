import { useEffect, useRef, useState } from "react";
import { Alert, Button, Spin } from "antd";
import { useTranslation } from "react-i18next";
import {
  advisorApi,
  type SurfaceCommand,
  type CloudState,
  type ArchiveState,
} from "../../api/modules/taxAdvisor";
import styles from "./index.module.less";

type Host = Window & { __kxczAdvisorHostKey?: string };

// Preserve native form state while the user visits the connected customer view.
// Never pass a window handle, a customer record or a login token to the child.
export function Embedded({
  visible,
  customer,
  onCloud,
  onArchive,
  reconnect,
}: {
  visible: boolean;
  customer: string;
  onCloud: (value: CloudState) => void;
  onArchive: (state: ArchiveState | undefined) => void;
  reconnect: number;
}) {
  const { t } = useTranslation();
  const target = useRef<HTMLDivElement>(null);
  const [error, setError] = useState(false);
  const [ready, setReady] = useState(false);
  const [attempt, retry] = useState(0);
  const showing = useRef(visible);
  const sync = useRef<() => void>(() => {});
  const connect = useRef<() => void>(() => {});
  useEffect(() => {
    connect.current();
  }, [reconnect]);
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
    let renewal = 0,
      linking = false;
    onCloud("connecting");
    onArchive(undefined);
    async function authorize() {
      if (stopped || failed || linking || !mounted) return;
      linking = true;
      window.clearTimeout(renewal);
      onCloud("connecting");
      let waitMs = 60000;
      try {
        const res = await advisorApi.cloud(key, lease);
        if (stopped || failed) return;
        onCloud(res.state || "unavailable");
        if (res.state === "connected" && res.expires_at) {
          waitMs = Math.max(10000, res.expires_at * 1000 - Date.now() - 60000);
        } else if (res.state === "disabled") return;
        else if (res.state === "busy") waitMs = 5000;
      } catch {
        if (stopped || failed) return;
        onCloud("unavailable");
      } finally {
        linking = false;
      }
      renewal = window.setTimeout(authorize, waitMs);
    }
    function send(op: SurfaceCommand["op"], bounds?: number[]) {
      const command = {
        op,
        bounds,
        lease,
        sequence: ++sequence,
        ...(op === "mount" && customer ? { customer_id: customer } : {}),
      };
      queue = queue
        .then(async () => {
          if ((stopped || failed) && op !== "close") return;
          const result = await advisorApi.surface(key, command);
          if (stopped || failed) return;
          if (result.archive) onArchive(result.archive);
          if (result.cloud_error && !linking) onCloud("unavailable");
          if (op === "mount") {
            setReady(true);
            connect.current = authorize;
            void authorize();
          }
        })
        .catch(() => {
          if (!stopped && !failed) {
            failed = true;
            onCloud("unavailable");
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
          '.octop-modal-wrap:not([style*="display: none"]), .octop-drawer-open, .octop-dropdown:not(.octop-dropdown-hidden), .octop-popover:not(.octop-popover-hidden), .octop-select-dropdown:not(.octop-select-dropdown-hidden)',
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
      window.clearTimeout(renewal);
      connect.current = () => {};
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
  }, [attempt, customer, onArchive, onCloud]);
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
