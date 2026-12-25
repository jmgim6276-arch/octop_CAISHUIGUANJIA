import { useEffect, useState } from "react";
import { advisorApi, type AdvisorStatus } from "../../api/modules/taxAdvisor";

// Only retry the read-only capability check. Never start a second Qt surface
// or interrupt an established lease when focus returns from the tray.
const retryDelays = [500, 1500];

export function useAdvisorStatus(preferNative: boolean) {
  const [status, setStatus] = useState<AdvisorStatus | null>();
  const [checking, setChecking] = useState(false);
  const [probe, setProbe] = useState(0);
  const ready = !!status?.native;

  useEffect(() => {
    if (ready) return;
    let disposed = false;
    let running = false;
    let retryable = true;
    let attempts = 0;
    let resumeUsed = false;
    let next: number | undefined;
    let timeout: number | undefined;
    let controller: AbortController | undefined;

    async function check() {
      next = undefined;
      if (disposed || running || (preferNative && document.hidden)) return;
      running = true;
      attempts++;
      setChecking(true);
      controller = new AbortController();
      const current = controller;
      timeout = window.setTimeout(() => current.abort(), 5000);
      let result: AdvisorStatus | null;
      try {
        result = await advisorApi.status(current.signal);
      } catch {
        result = null;
      } finally {
        window.clearTimeout(timeout);
        running = false;
      }
      if (disposed) return;
      retryable =
        !result?.native &&
        result?.native_reason !== "not_local" &&
        result?.native_reason !== "runtime_unavailable";
      if (preferNative && retryable && attempts <= retryDelays.length) {
        next = window.setTimeout(check, retryDelays[attempts - 1]);
        return;
      }
      setStatus(result);
      setChecking(false);
    }

    function resume() {
      if (document.hidden || running || next !== undefined || !retryable)
        return;
      // A scheduled attempt may have paused while the app was hidden.
      // After exhaustion, give one restore a single extra check.
      if (attempts > retryDelays.length) {
        if (resumeUsed) return;
        resumeUsed = true;
      }
      void check();
    }

    if (preferNative) {
      window.addEventListener("focus", resume);
      document.addEventListener("visibilitychange", resume);
    }
    void check();
    function dispose() {
      disposed = true;
      window.clearTimeout(timeout);
      window.clearTimeout(next);
      controller?.abort();
      window.removeEventListener("focus", resume);
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("octop:auth-clearing", dispose);
    }
    window.addEventListener("octop:auth-clearing", dispose);
    return dispose;
  }, [preferNative, probe, ready]);

  return { status, checking, retry: () => setProbe((n) => n + 1) };
}
