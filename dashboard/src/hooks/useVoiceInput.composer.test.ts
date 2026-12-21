import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useVoiceInput } from "./useVoiceInput";

const config = vi.hoisted(() => ({ stt: "server", stt_realtime: false }));
vi.mock("./useVoiceConfig", () => ({
  cachedActiveVoice: () => config,
  fetchActiveVoice: async () => config,
  useVoiceConfig: () => ({ active: config }),
}));
vi.mock("@/utils/antdMessage", () => ({
  message: { error: vi.fn(), info: vi.fn() },
}));

afterEach(() => {
  config.stt = "server";
  vi.unstubAllGlobals();
});

describe("composer microphone lifecycle", () => {
  it("releases a stream that arrived after a short hold ended", async () => {
    const stop = vi.fn();
    const construct = vi.fn();
    vi.stubGlobal("navigator", {
      mediaDevices: {
        getUserMedia: async () => ({ getTracks: () => [{ stop }] }),
      },
    });
    vi.stubGlobal("MediaRecorder", construct);
    const { result } = renderHook(() => useVoiceInput({ onText: vi.fn() }));
    await act(async () => {
      const pending = result.current.start();
      await result.current.stop();
      await pending;
    });
    expect(stop).toHaveBeenCalledOnce();
    expect(construct).not.toHaveBeenCalled();
    expect(result.current.recording).toBe(false);
  });

  it("releases every microphone track after manually stopping a server recording", async () => {
    const stop = vi.fn();
    vi.stubGlobal("navigator", {
      mediaDevices: {
        getUserMedia: async () => ({ getTracks: () => [{ stop }] }),
      },
    });
    vi.stubGlobal(
      "MediaRecorder",
      class {
        stream: MediaStream;
        constructor(stream: MediaStream) {
          this.stream = stream;
        }
        static isTypeSupported() {
          return true;
        }
        state = "recording";
        onstop?: () => void;
        start() {}
        stop() {
          this.state = "inactive";
          this.onstop?.();
        }
      },
    );
    const { result } = renderHook(() => useVoiceInput({ onText: vi.fn() }));
    await act(async () => result.current.start());
    expect(result.current.recording).toBe(true);
    await act(async () => result.current.stop());
    expect(stop).toHaveBeenCalledOnce();
    expect(result.current.recording).toBe(false);
  });

  it("lets the user stop browser speech manually and ignores late text after switching drafts", async () => {
    config.stt = "browser";
    const onText = vi.fn();
    const abort = vi.fn();
    const stop = vi.fn();
    let finish!: () => void;
    vi.stubGlobal(
      "SpeechRecognition",
      class {
        onend?: () => void;
        onresult?: (e: unknown) => void;
        abort = abort;
        stop = stop;
        start() {
          finish = () => {
            this.onresult?.({
              resultIndex: 0,
              results: [{ 0: { transcript: "first" }, isFinal: true }],
            });
            this.onend?.();
          };
        }
      },
    );
    const { result, rerender } = renderHook(
      (scope: string) => useVoiceInput({ scope, onText }),
      { initialProps: "first" },
    );
    let pending!: Promise<void>;
    act(() => {
      pending = result.current.start();
    });
    expect(result.current.recording).toBe(true);
    await act(async () => result.current.stop());
    expect(stop).toHaveBeenCalledOnce();
    rerender("second");
    expect(abort).toHaveBeenCalledOnce();
    await act(async () => {
      finish();
      await pending;
    });
    expect(onText).not.toHaveBeenCalled();
    expect(result.current.transcribing).toBe(false);
  });
});
