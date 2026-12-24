import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { getApiUrl, getWsUrl } from "../api/config";
import { voiceApi, type ActiveVoice } from "../api/modules/voice";
import { getAuthToken } from "../api/request";
import { speechLocaleFromUi } from "../utils/localePrefs";
import { PcmFrameBuffer, downsampleToPcm16 } from "../utils/pcmCapture";
import { RealtimeSttClient } from "../utils/realtimeStt";
import {
  cachedActiveVoice,
  fetchActiveVoice,
  useVoiceConfig,
} from "./useVoiceConfig";

import { message as antMessage } from "@/utils/antdMessage";

interface BrowserSpeechRecognitionAlternative {
  transcript?: string;
}

interface BrowserSpeechRecognitionResult {
  isFinal: boolean;
  length: number;
  [index: number]: BrowserSpeechRecognitionAlternative;
}

interface BrowserSpeechRecognitionResultEvent {
  resultIndex: number;
  results: ArrayLike<BrowserSpeechRecognitionResult> & { length: number };
}

interface BrowserSpeechRecognitionErrorEvent {
  error?: string;
}

interface BrowserSpeechRecognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((event: BrowserSpeechRecognitionResultEvent) => void) | null;
  onerror: ((event: BrowserSpeechRecognitionErrorEvent) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop?: () => void;
  abort?: () => void;
}

type SpeechRecognitionCtor = new () => BrowserSpeechRecognition;
const BROWSER_STT_TIMEOUT_MS = 15000;

function getSpeechRecognition(): SpeechRecognitionCtor | null {
  const w = window as Window & {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

function browserSttAvailable(): boolean {
  return getSpeechRecognition() !== null;
}

function localVoiceEndpoint(): boolean {
  const url = new URL(getApiUrl("/voice/stt"), window.location.href);
  return (
    url.origin === window.location.origin &&
    ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)
  );
}

const WAV_SAMPLE_RATE = 16000;
// A review threshold for Windows dictation only, not a calibrated word accuracy.
const WINDOWS_REVIEW_THRESHOLD = 0.5;

/**
 * Re-encode a recorded blob as 16kHz mono PCM16 WAV.
 *
 * Server STT providers reject browser recording containers (e.g. Tencent ASR
 * does not accept webm). Decoding via Web Audio and uploading plain WAV works
 * for every provider. Falls back to the original blob when the browser cannot
 * decode it.
 */
async function recordedBlobToWav(blob: Blob): Promise<Blob> {
  const Ctor =
    window.AudioContext ??
    (window as Window & { webkitAudioContext?: typeof AudioContext })
      .webkitAudioContext;
  if (!Ctor) return blob;
  const ctx = new Ctor();
  try {
    const decoded = await ctx.decodeAudioData(await blob.arrayBuffer());
    const length = Math.max(1, Math.round(decoded.duration * WAV_SAMPLE_RATE));
    const offline = new OfflineAudioContext(1, length, WAV_SAMPLE_RATE);
    const source = offline.createBufferSource();
    source.buffer = decoded;
    source.connect(offline.destination);
    source.start();
    const rendered = await offline.startRendering();
    const samples = rendered.getChannelData(0);
    const pcm = new Int16Array(samples.length);
    for (let i = 0; i < samples.length; i += 1) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    const header = new ArrayBuffer(44);
    const view = new DataView(header);
    const writeStr = (offset: number, text: string) => {
      for (let i = 0; i < text.length; i += 1) {
        view.setUint8(offset + i, text.charCodeAt(i));
      }
    };
    writeStr(0, "RIFF");
    view.setUint32(4, 36 + pcm.byteLength, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true); // PCM
    view.setUint16(22, 1, true); // mono
    view.setUint32(24, WAV_SAMPLE_RATE, true);
    view.setUint32(28, WAV_SAMPLE_RATE * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, "data");
    view.setUint32(40, pcm.byteLength, true);
    return new Blob([header, pcm.buffer], { type: "audio/wav" });
  } catch {
    return blob;
  } finally {
    void ctx.close();
  }
}

/** Pick the best MIME type supported by the current browser for recording. */
function pickRecorderMimeType(): string {
  const types = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/mp4",
    "audio/ogg",
  ];
  for (const t of types) {
    if (MediaRecorder.isTypeSupported(t)) return t;
  }
  return "";
}

/**
 * Native Web Speech API transcription.
 *
 * Important: settle only on `onend` / error / timeout. Resolving in `onresult`
 * races Chrome's `onend` and often yields empty text for Chinese utterances.
 */
async function transcribeWithBrowser(
  language: string,
  onReady: (rec: BrowserSpeechRecognition) => void,
): Promise<string> {
  const Ctor = getSpeechRecognition();
  if (!Ctor) {
    throw new Error("SpeechRecognition not supported");
  }
  return new Promise((resolve, reject) => {
    const rec = new Ctor();
    let settled = false;
    let finalText = "";
    let interimText = "";
    let timer = 0;
    let lastError: string | undefined;

    const settle = (fn: () => void) => {
      if (settled) return;
      settled = true;
      if (timer) window.clearTimeout(timer);
      rec.onresult = null;
      rec.onerror = null;
      rec.onend = null;
      fn();
    };

    rec.lang = language;
    rec.continuous = false;
    rec.interimResults = true;
    rec.maxAlternatives = 1;

    rec.onresult = (event) => {
      let finals = "";
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const result = event.results[i];
        const piece = result?.[0]?.transcript ?? "";
        if (result?.isFinal) finals += piece;
        else interim += piece;
      }
      if (finals) finalText += finals;
      interimText = interim;
    };

    rec.onerror = (event) => {
      lastError = event.error;
      // no-speech / aborted: let onend resolve with whatever we have.
      if (event.error === "no-speech" || event.error === "aborted") return;
      settle(() => {
        if (event.error === "network") {
          reject(new Error("browser STT network"));
          return;
        }
        reject(new Error(`browser STT failed: ${event.error ?? "unknown"}`));
      });
    };

    rec.onend = () => {
      const text = (finalText || interimText).trim();
      settle(() => {
        if (
          !text &&
          lastError &&
          lastError !== "no-speech" &&
          lastError !== "aborted"
        ) {
          reject(new Error(`browser STT failed: ${lastError}`));
          return;
        }
        resolve(text);
      });
    };

    timer = window.setTimeout(() => {
      try {
        rec.stop?.();
      } catch {
        // Browser implementations differ; the timeout still settles below.
      }
      settle(() => {
        const text = (finalText || interimText).trim();
        if (text) resolve(text);
        else reject(new Error("browser STT timed out"));
      });
    }, BROWSER_STT_TIMEOUT_MS);

    try {
      rec.start();
      onReady(rec);
    } catch (err) {
      settle(() =>
        reject(err instanceof Error ? err : new Error("browser STT failed")),
      );
    }
  });
}

/** Check whether the browser can record audio (requires secure context). */
export function canRecordAudio(): boolean {
  return !!navigator.mediaDevices?.getUserMedia && "MediaRecorder" in window;
}

/** Check whether any STT method is available. */
export function isSttAvailable(): boolean {
  if (canRecordAudio()) return true; // server STT via MediaRecorder
  return browserSttAvailable(); // browser STT (Chrome / Edge)
}

export interface VoiceInputOptions {
  /** Release audio and discard late transcripts when this draft changes. */
  scope?: string;
  /** Called when a capture session starts, before any transcript arrives. */
  onStart?: () => void;
  /** Cumulative transcript while the session is still being refined. */
  onInterim?: (text: string) => void;
  /** Cumulative transcript of the session; the realtime path calls it per sentence. */
  onText: (text: string) => void;
}

/** Live 16 kHz capture feeding the realtime STT WebSocket. */
interface RealtimeCapture {
  client: RealtimeSttClient;
  stream: MediaStream;
  ctx: AudioContext;
  source: MediaStreamAudioSourceNode;
  processor: ScriptProcessorNode;
  sink: GainNode;
}

function realtimeSttUrl(language: string): string {
  const params = new URLSearchParams({
    locale: language.toLowerCase().startsWith("zh") ? "zh" : "en",
  });
  const token = getAuthToken();
  if (token) params.set("token", token);
  return `${getWsUrl("/voice/stt-stream")}?${params.toString()}`;
}

function audioContextCtor(): typeof AudioContext | null {
  return (
    window.AudioContext ??
    (window as Window & { webkitAudioContext?: typeof AudioContext })
      .webkitAudioContext ??
    null
  );
}

export function useVoiceInput(options: VoiceInputOptions) {
  const { t, i18n } = useTranslation();
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const starting = useRef(false);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const recordingProvider = useRef("");
  const durationLimit = useRef<number | undefined>(undefined);
  const captureRef = useRef<RealtimeCapture | null>(null);
  // getUserMedia may resolve after a short press was released, or after a
  // different customer took over the composer.
  const session = useRef(0);
  const browserRef = useRef<BrowserSpeechRecognition | null>(null);
  // Keep the latest callbacks without rebuilding every capture closure.
  const optionsRef = useRef(options);
  optionsRef.current = options;
  const { active } = useVoiceConfig();

  // Follow dashboard UI locale — not navigator.language (often en-US on
  // machines used with Chinese UI / Chinese speech).
  const language = speechLocaleFromUi(i18n.language);

  const teardownRealtime = useCallback(() => {
    const capture = captureRef.current;
    captureRef.current = null;
    if (!capture) return;
    capture.processor.onaudioprocess = null;
    capture.processor.disconnect();
    capture.source.disconnect();
    capture.sink.disconnect();
    capture.stream.getTracks().forEach((track) => track.stop());
    void capture.ctx.close();
  }, []);

  const cancelCapture = useCallback(() => {
    session.current++;
    starting.current = false;
    window.clearTimeout(durationLimit.current);
    chunksRef.current = [];
    browserRef.current?.abort?.();
    browserRef.current = null;
    const recorder = mediaRecorderRef.current;
    mediaRecorderRef.current = null;
    if (recorder && recorder.state !== "inactive") recorder.stop();
    recorder?.stream.getTracks().forEach((track) => track.stop());
    captureRef.current?.client.close();
    teardownRealtime();
  }, [teardownRealtime]);

  useLayoutEffect(() => {
    setRecording(false);
    setTranscribing(false);
    return cancelCapture;
  }, [options.scope, cancelCapture]);

  const finishRealtime = useCallback(() => {
    teardownRealtime();
    setRecording(false);
    setTranscribing(false);
  }, [teardownRealtime]);

  const startRealtime = useCallback(
    async (current: number) => {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
        },
      });
      const Ctor = audioContextCtor();
      if (session.current !== current || !Ctor) {
        stream.getTracks().forEach((track) => track.stop());
        if (!Ctor) throw new Error("AudioContext unavailable");
        return;
      }
      const ctx = new Ctor();
      const source = ctx.createMediaStreamSource(stream);
      const processor = ctx.createScriptProcessor(1024, 1, 1);
      const sink = ctx.createGain();
      sink.gain.value = 0; // keep the graph running without echoing the mic

      const client = new RealtimeSttClient(realtimeSttUrl(language), {
        onInterim: (text) => {
          if (session.current === current) optionsRef.current.onInterim?.(text);
        },
        onFinal: (text) => {
          if (session.current === current && text)
            optionsRef.current.onText(text);
        },
        onDone: () => {
          if (session.current === current) finishRealtime();
        },
        onError: (message) => {
          if (session.current !== current) return;
          finishRealtime();
          antMessage.error(message || t("voice.realtimeFailed"));
        },
      });

      captureRef.current = { client, stream, ctx, source, processor, sink };
      const frames = new PcmFrameBuffer();
      processor.onaudioprocess = (event) => {
        const pcm = downsampleToPcm16(
          event.inputBuffer.getChannelData(0),
          ctx.sampleRate,
        );
        for (const frame of frames.push(pcm)) client.send(frame);
      };
      source.connect(processor);
      processor.connect(sink);
      sink.connect(ctx.destination);

      // Frames are buffered until the server reports ready; failures surface
      // through `onError`, so the connect rejection needs no extra handling.
      void client.connect().catch(() => undefined);
      setRecording(true);
    },
    [finishRealtime, language, t],
  );

  const stopRealtime = useCallback(() => {
    const capture = captureRef.current;
    if (!capture) return;
    capture.processor.onaudioprocess = null;
    capture.processor.disconnect();
    capture.source.disconnect();
    capture.sink.disconnect();
    capture.stream.getTracks().forEach((track) => track.stop());
    setRecording(false);
    setTranscribing(true);
    // `end` makes the server flush its final sentences, then `onDone` clears.
    capture.client.end();
  }, []);

  const stopRecording = useCallback(async () => {
    if (starting.current) {
      // A release before the recorder starts must never transcribe a partial clip.
      cancelCapture();
      return;
    }
    const current = session.current;
    window.clearTimeout(durationLimit.current);
    if (browserRef.current) {
      setRecording(false);
      setTranscribing(true);
      browserRef.current.stop?.();
      return;
    }
    if (captureRef.current) {
      stopRealtime();
      return;
    }
    const recorder = mediaRecorderRef.current;
    if (!recorder || recorder.state === "inactive") {
      session.current++;
      setRecording(false);
      return;
    }
    const provider = recordingProvider.current;
    const offline = provider === "browser";
    await new Promise<void>((resolve) => {
      recorder.onstop = () => {
        recorder.stream.getTracks().forEach((track) => track.stop());
        resolve();
      };
      recorder.stop();
    });
    if (session.current !== current) return;
    mediaRecorderRef.current = null;
    setRecording(false);

    const blob = new Blob(chunksRef.current, {
      type: chunksRef.current[0]?.type || "audio/webm",
    });
    chunksRef.current = [];
    if (!blob.size) return;

    setTranscribing(true);
    try {
      // Pin the provider from the start of recording. A change in voice
      // settings must never forward a local recording to a cloud provider.
      const upload = await recordedBlobToWav(blob);
      if (session.current !== current) return;
      if (offline && (!localVoiceEndpoint() || upload.type !== "audio/wav")) {
        antMessage.error(t("voice.windowsSttFailed"));
        return;
      }
      const result = await voiceApi.transcribe(upload, language, provider);
      if (session.current !== current) return;
      const text = result.text?.trim() ?? "";
      if (!text) {
        antMessage.info(t("voice.sttEmpty"));
      } else {
        optionsRef.current.onText(text);
        if (offline && result.local_engine === "windows") {
          antMessage.warning(t("voice.windowsSttFallback"), 6);
        } else if (
          offline &&
          result.local_engine === "paraformer" &&
          /[零〇一二三四五六七八九十百千万亿两点0-9％%元]|不要|禁止|无需|不得/.test(
            text,
          )
        ) {
          antMessage.info(t("voice.reviewDraft"), 5);
        } else if (
          offline &&
          result.confidence != null &&
          result.confidence < WINDOWS_REVIEW_THRESHOLD
        ) {
          antMessage.warning(t("voice.windowsSttUncertain"), 6);
        }
      }
    } catch (err) {
      if (session.current !== current) return;
      const msg = err instanceof Error ? err.message : "";
      if (offline) {
        antMessage.error(t("voice.windowsSttFailed"));
      } else if (msg.includes("VOICE_BROWSER_ONLY") || msg.includes("422")) {
        antMessage.error(t("voice.sttProviderRequired"));
      } else {
        antMessage.error(t("voice.sttFailed"));
      }
    } finally {
      if (session.current === current) setTranscribing(false);
    }
  }, [t, language, stopRealtime, cancelCapture]);

  const startRecording = useCallback(async () => {
    if (
      starting.current ||
      recording ||
      transcribing ||
      mediaRecorderRef.current
    )
      return;
    starting.current = true;
    // Read cached config synchronously to stay in the user-gesture stack.
    let active: ActiveVoice | null = cachedActiveVoice();
    const current = ++session.current;

    if (!active) {
      // At first launch wait for the actual provider before opening a mic.
      // Guessing "browser" here bypasses the desktop's offline recognizer.
      try {
        active = await fetchActiveVoice();
      } catch {
        if (session.current === current) {
          starting.current = false;
          antMessage.error(t("voice.sttFailed"));
        }
        return;
      }
      if (session.current !== current) return;
    }
    const offline = active.stt === "browser" && active.stt_windows === true;
    if (offline && !localVoiceEndpoint()) {
      starting.current = false;
      antMessage.error(t("voice.windowsSttFailed"));
      return;
    }
    if (!offline) {
      starting.current = false;
      setRecording(true);
      optionsRef.current.onStart?.();
    }
    if (
      !offline &&
      active.stt_realtime &&
      canRecordAudio() &&
      audioContextCtor()
    ) {
      // Realtime STT: stream PCM and let results arrive while speaking.
      try {
        await startRealtime(current);
      } catch {
        if (session.current !== current) return;
        setRecording(false);
        antMessage.error(t("voice.micDenied"));
        return;
      }
      return;
    }

    if (active.stt === "browser" && !offline) {
      if (!browserSttAvailable()) {
        setRecording(false);
        antMessage.error(t("voice.sttProviderRequired"));
        return;
      }
      // Browser STT: use the native SpeechRecognition API directly.
      try {
        const text = await transcribeWithBrowser(language, (rec) => {
          browserRef.current = rec;
        });
        if (session.current !== current) return;
        if (text) optionsRef.current.onText(text);
        else antMessage.info(t("voice.sttEmpty"));
      } catch (err) {
        if (session.current !== current) return;
        const msg = err instanceof Error ? err.message : "";
        if (msg.includes("network")) {
          antMessage.error(t("voice.sttNetworkFailed"));
        } else {
          antMessage.error(t("voice.sttFailed"));
        }
      } finally {
        if (session.current === current) {
          browserRef.current = null;
          setRecording(false);
          setTranscribing(false);
        }
      }
      return;
    }

    // Server STT: record audio via MediaRecorder, then transcribe.
    if (!canRecordAudio()) {
      starting.current = false;
      setRecording(false);
      antMessage.error(t("voice.micNotAvailable"));
      return;
    }

    let stream: MediaStream | undefined;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (session.current !== current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      const mimeType = pickRecorderMimeType();
      const recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (e) => {
        if (session.current === current && e.data.size > 0)
          chunksRef.current.push(e.data);
      };
      mediaRecorderRef.current = recorder;
      recordingProvider.current = active.stt;
      if (offline) {
        recorder.onstart = () => {
          if (session.current !== current || !starting.current) return;
          starting.current = false;
          optionsRef.current.onStart?.();
          setRecording(true);
          // Leave a little headroom for the final WebM frame and WAV rounding.
          durationLimit.current = window.setTimeout(() => {
            if (session.current === current) void stopRecording();
          }, 119_000);
        };
        recorder.onerror = () => {
          if (session.current !== current) return;
          cancelCapture();
          setRecording(false);
          antMessage.error(t("voice.windowsSttFailed"));
        };
      }
      recorder.start();
    } catch {
      stream?.getTracks().forEach((track) => track.stop());
      if (session.current !== current) return;
      starting.current = false;
      mediaRecorderRef.current = null;
      setRecording(false);
      antMessage.error(t("voice.micDenied"));
    }
  }, [
    t,
    language,
    startRealtime,
    stopRecording,
    cancelCapture,
    recording,
    transcribing,
  ]);

  const toggle = useCallback(() => {
    if (transcribing) return;
    if (recording || starting.current) void stopRecording();
    else void startRecording();
  }, [recording, transcribing, startRecording, stopRecording]);

  return {
    recording,
    transcribing,
    /** Realtime speech defaults to press-and-hold. */
    realtime: active.stt_realtime === true,
    start: startRecording,
    stop: stopRecording,
    toggle,
  };
}
