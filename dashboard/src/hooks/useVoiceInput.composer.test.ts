import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { voiceApi } from "../api/modules/voice";
import * as apiConfig from "../api/config";
import { useVoiceInput } from "./useVoiceInput";

const config = vi.hoisted(() => ({
  stt: "server",
  stt_realtime: false,
  stt_windows: false,
}));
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
  config.stt_windows = false;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("composer microphone lifecycle", () => {
  it("keeps desktop dictation on the local route even if settings change", async () => {
    config.stt = "browser";
    config.stt_windows = true;
    const speech = vi.fn();
    const stop = vi.fn();
    const onText = vi.fn();
    const upload = vi
      .spyOn(voiceApi, "transcribe")
      .mockResolvedValue({ text: "查询发票" });
    vi.spyOn(apiConfig, "getApiUrl").mockReturnValue("/api/voice/stt");
    vi.stubGlobal("SpeechRecognition", speech);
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
        ondataavailable?: (e: { data: Blob }) => void;
        start() {}
        stop() {
          this.state = "inactive";
          this.ondataavailable?.({
            data: new Blob(["fixture"], { type: "audio/wav" }),
          });
          this.onstop?.();
        }
      },
    );
    const { result } = renderHook(() => useVoiceInput({ onText }));
    await act(async () => result.current.start());
    expect(result.current.recording).toBe(true);
    config.stt = "cloud";
    await act(async () => result.current.stop());
    expect(speech).not.toHaveBeenCalled();
    expect(stop).toHaveBeenCalledOnce();
    expect(upload).toHaveBeenCalledWith(
      expect.any(Blob),
      expect.any(String),
      "browser",
    );
    expect(onText).toHaveBeenCalledWith("查询发票");
    expect(result.current.transcribing).toBe(false);
  });

  it("refuses desktop dictation before starting capture on a remote origin", async () => {
    config.stt = "browser";
    config.stt_windows = true;
    const mic = vi.fn();
    const speech = vi.fn();
    vi.stubGlobal("navigator", { mediaDevices: { getUserMedia: mic } });
    vi.stubGlobal("SpeechRecognition", speech);
    vi.spyOn(apiConfig, "getApiUrl").mockReturnValue(
      "https://outside.invalid/api/voice/stt",
    );
    const { result } = renderHook(() => useVoiceInput({ onText: vi.fn() }));
    await act(async () => result.current.start());
    expect(mic).not.toHaveBeenCalled();
    expect(speech).not.toHaveBeenCalled();
    expect(result.current.recording).toBe(false);
  });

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
