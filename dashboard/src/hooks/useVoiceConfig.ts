import { useCallback, useEffect, useState } from "react";
import { voiceApi, type ActiveVoice } from "../api/modules/voice";

let cachedActive: ActiveVoice | null = null;
let inflight: Promise<ActiveVoice> | null = null;

/** Read the cached voice config synchronously (no network). */
export function cachedActiveVoice(): ActiveVoice | null {
  return cachedActive;
}

export async function fetchActiveVoice(force = false): Promise<ActiveVoice> {
  if (!force && cachedActive) return cachedActive;
  if (!force && inflight) return inflight;
  const request = voiceApi.getActive();
  inflight = request;
  try {
    const active = await request;
    if (inflight === request) cachedActive = active;
    return active;
  } finally {
    if (inflight === request) inflight = null;
  }
}

export function invalidateVoiceConfigCache() {
  cachedActive = null;
  inflight = null;
}

/** Pre-fetch the active voice config so `cachedActiveVoice()` returns it. */
export function prefetchVoiceConfig(): void {
  void fetchActiveVoice().catch(() => undefined);
}

export function useVoiceConfig() {
  const [active, setActive] = useState<ActiveVoice>(
    () =>
      cachedActiveVoice() ?? {
        stt: "browser",
        tts: "browser",
        stt_realtime: false,
      },
  );
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const next = await fetchActiveVoice(true);
      setActive(next);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh().catch(() => undefined);
  }, [refresh]);

  return { active, loading, refresh };
}
