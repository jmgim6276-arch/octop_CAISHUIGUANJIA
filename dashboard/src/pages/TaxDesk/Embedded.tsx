import { useEffect, useRef, useState } from "react";
import { Alert, Button, Spin } from "antd";
import { useTranslation } from "react-i18next";
import {
  advisorApi,
  type SurfaceCommand,
  type CloudState,
  type ArchiveState,
} from "../../api/modules/taxAdvisor";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { HostDialog, type HostDialogKind } from "./HostDialog";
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
  const userId = useCurrentUser()?.id;
  const target = useRef<HTMLDivElement>(null);
  const [dialog, setDialog] = useState<HostDialogKind | null>(null);
  const dismiss = useRef<() => void>(() => {});
  const [error, setError] = useState<"host" | "open" | "lost" | null>(null);
  const restart = useRef<() => void>(() => {});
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
    if (!visible) dismiss.current();
    sync.current();
  }, [visible]);
  useEffect(() => {
    const element = target.current!;
    let sequence = 0,
      stopped = false,
      mounted = false,
      failed = false;
    restart.current = () => {
      if (stopped || !failed || !showing.current || document.hidden) return;
      restart.current = () => {};
      setError(null);
      setReady(false);
      retry((n) => n + 1);
    };
    let last = "",
      raf = 0;
    const lease = crypto.randomUUID();
    let queue = Promise.resolve();
    let pendingDialog: HostDialogKind | null = null;
    dismiss.current = () => {
      pendingDialog = null;
      setDialog(null);
      sync.current();
    };
    let key = "";
    let deadline = Date.now() + 10000;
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
    function unobstructed() {
      return (
        showing.current &&
        document.visibilityState !== "hidden" &&
        !document.querySelector(
          '.octop-modal-wrap:not([style*="display: none"]), .octop-drawer-open, .octop-dropdown:not(.octop-dropdown-hidden), .octop-popover:not(.octop-popover-hidden), .octop-select-dropdown:not(.octop-select-dropdown-hidden)',
        )
      );
    }

    function send(
      op: SurfaceCommand["op"],
      bounds?: number[],
      afterHide?: HostDialogKind,
    ) {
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
          // Retry only an idempotent heartbeat of this lease. A missing
          // response does not prove the user's original window has closed.
          const result = await advisorApi.surface(key, command).catch((err) => {
            if (op !== "heartbeat" || stopped || failed) throw err;
            return advisorApi.surface(key, command);
          });
          if (stopped || failed) return;
          if (result.archive) onArchive(result.archive);
          if (result.cloud_error && !linking) onCloud("unavailable");
          if (op === "mount") {
            setReady(true);
            connect.current = authorize;
            void authorize();
          }
          // An HWND overlays the whole WebView. Wait for the native child to
          // hide before presenting a host dialog, then restore the same lease.
          if (afterHide && pendingDialog === afterHide) {
            if (unobstructed()) setDialog(afterHide);
            else dismiss.current();
            return;
          }
          if (
            !result.host_action ||
            !last ||
            pendingDialog ||
            !unobstructed() ||
            op === "hide"
          )
            return;
          switch (result.host_action) {
            case "refresh":
              void authorize();
              break;
            case "account":
            case "updates":
            case "logout":
              pendingDialog = result.host_action;
              last = "";
              send("hide", undefined, pendingDialog);
              break;
          }
        })
        .catch(() => {
          if (!stopped && !failed) {
            failed = true;
            onCloud("unavailable");
            setError(op === "mount" ? "open" : "lost");
            // Do not close a possibly live workspace on a transport error.
            // The user chooses whether to replace it with a fresh session.
            if (mounted) {
              void advisorApi
                .surface(key, { op: "hide", lease, sequence: ++sequence })
                .catch(() => {});
            }
          }
        });
    }
    function update(heartbeat = false) {
      if (stopped || failed) return;
      key ||= (window as Host).__kxczAdvisorHostKey || "";
      if (!key) {
        if (!document.hidden && Date.now() > deadline) {
          failed = true;
          setError("host");
        }
        return;
      }
      const rect = element.getBoundingClientRect();
      const w = window.innerWidth,
        h = window.innerHeight;
      const active =
        !pendingDialog &&
        unobstructed() &&
        w > 0 &&
        h > 0 &&
        rect.width > 0 &&
        rect.height > 0 &&
        rect.top > 0 &&
        rect.top < h &&
        rect.left < w;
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
    function resume(event: Event) {
      if (stopped || failed) return;
      if (!key && !document.hidden && event.type === "visibilitychange")
        deadline = Date.now() + 10000;
      update(!document.hidden && mounted);
    }
    document.addEventListener("visibilitychange", resume);
    window.addEventListener("focus", resume);
    const wait = window.setInterval(() => {
      if (key || failed) window.clearInterval(wait);
      else update();
    }, 100);
    // Visible native controls report clicks through the next heartbeat.
    // Keep the slower lease renewal for hidden surfaces.
    let ticks = 0;
    const pulse = window.setInterval(() => {
      if (last || ++ticks >= 5) {
        ticks = 0;
        update(true);
      }
    }, 700);
    function dispose() {
      if (stopped) return;
      stopped = true;
      restart.current = () => {};
      setError(null);
      setDialog(null);
      dismiss.current = () => {};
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
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("focus", resume);
      window.removeEventListener("pagehide", dispose);
      window.removeEventListener("octop:auth-clearing", dispose);
      cancelAnimationFrame(raf);
      sync.current = () => {};
    }
    window.addEventListener("pagehide", dispose);
    window.addEventListener("octop:auth-clearing", dispose);
    schedule();
    return dispose;
  }, [attempt, customer, onArchive, onCloud, userId]);
  return (
    <div
      ref={target}
      className={styles.surface}
      hidden={!visible}
      data-testid="advisor-surface"
    >
      {visible && dialog && !error && (
        <HostDialog kind={dialog} onClose={() => dismiss.current()} />
      )}
      {error ? (
        <Alert
          type="warning"
          showIcon
          message={t(
            error === "lost"
              ? "taxDesk.nativeDisconnected"
              : error === "host"
              ? "taxDesk.nativeHostUnavailable"
              : "taxDesk.openFailed",
          )}
          action={
            <Button onClick={() => restart.current()}>
              {t(error === "lost" ? "taxDesk.nativeReopen" : "taxDesk.retry")}
            </Button>
          }
        />
      ) : (
        !ready && <Spin />
      )}
    </div>
  );
}
