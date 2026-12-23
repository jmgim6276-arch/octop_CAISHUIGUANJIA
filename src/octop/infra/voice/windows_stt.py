"""Windows desktop dictation. Audio stays in the loopback process and a private pipe."""

from __future__ import annotations

import asyncio
import io
import json
import os
import subprocess
import sys
import threading
import wave
from pathlib import Path

from octop.config import OctopConfig
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.voice import paraformer
from octop.infra.voice.adapters import STTResult

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_SAMPLE_RATE = 16_000
_MAX_FRAMES = _SAMPLE_RATE * 120
MAX_UPLOAD = _MAX_FRAMES * 2 + 4096
_RECOGNIZER = threading.BoundedSemaphore(1)

# System.Speech uses an installed dictation engine, not Microsoft's online
# dictation service. The command is constant. Only raw PCM and a language
# discriminator travel through stdin. Nothing from the request is executable.
_RECOGNIZE = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$stdin = [Console]::OpenStandardInput()
$language = if ($stdin.ReadByte() -eq 1) { 'en-US' } else { 'zh-CN' }
$audio = [IO.MemoryStream]::new()
$stdin.CopyTo($audio)
$audio.Position = 0
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
    16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono)
$engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new([cultureinfo]$language)
try {
    $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
    $engine.SetInputToAudioStream($audio, $format)
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    # SAPI detaches the input at EOF. A final Recognize() may report
    # InvalidOperationException instead of returning an empty result.
    while ($true) {
        try { $result = $engine.Recognize() }
        catch [System.InvalidOperationException] {
            if ($audio.Position -ge $audio.Length) { break }
            throw
        }
        if ($null -eq $result) { break }
        $segment = @{ text = $result.Text; confidence = $result.Confidence }
        [Console]::WriteLine((ConvertTo-Json -InputObject $segment -Compress))
    }
} finally {
    $engine.Dispose()
    $audio.Dispose()
}
"""


def enabled(config: OctopConfig, peer: str, host: str) -> bool:
    """Only the company desktop backend, bound and accessed locally."""
    return (
        sys.platform == "win32"
        and config.company_auth_mode == "client"
        and config.bind_host in _LOOPBACK
        and peer in _LOOPBACK
        and host in _LOOPBACK
        and bool(os.environ.get("OCTOP_DESKTOP_EXECUTABLE"))
        and bool(os.environ.get("OCTOP_GREEN_PACKAGES"))
    )


def _decode(audio: bytes) -> bytes:
    try:
        with wave.open(io.BytesIO(audio)) as wav:
            frames = wav.getnframes()
            if (
                wav.getnchannels() == 1
                and wav.getsampwidth() == 2
                and wav.getframerate() == _SAMPLE_RATE
                and wav.getcomptype() == "NONE"
                and 0 < frames <= _MAX_FRAMES
            ):
                pcm: bytes = wav.readframes(frames)
                if len(pcm) == frames * 2:
                    return pcm
    except (EOFError, wave.Error, OSError, ValueError):
        pass
    raise OctopError(
        ErrorCode.SLASH_BAD_ARGS, "expected up to two minutes of 16 kHz mono PCM16 WAV"
    )


def _recognize(pcm: bytes, language: str) -> STTResult:
    if not _RECOGNIZER.acquire(blocking=False):
        raise OctopError(ErrorCode.VOICE_REALTIME_UNAVAILABLE, "Windows dictation is busy")
    try:
        desktop_zh = language == "zh-CN" and bool(os.environ.get("OCTOP_GREEN_PACKAGES"))
        if desktop_zh:
            local = paraformer.recognize(pcm)
            if local is not None:
                return local
        shell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run(
            [str(shell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _RECOGNIZE],
            input=(b"\x01" if language == "en-US" else b"\x00") + pcm,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=45,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=True,
        )
        phrases: list[str] = []
        scores: list[float] = []
        for line in result.stdout.decode("utf-8-sig").splitlines():
            segment = json.loads(line)
            if not isinstance(segment, dict) or not isinstance(segment.get("text"), str):
                raise ValueError
            text = segment["text"].strip()
            if not text:
                continue
            score = segment.get("confidence")
            if (
                not isinstance(score, (int, float))
                or isinstance(score, bool)
                or not 0 <= score <= 1
            ):
                raise ValueError
            phrases.append(text)
            scores.append(score)
        # One uncertain phrase can change an amount or a date in a longer request.
        return STTResult(
            (" " if language == "en-US" else "，").join(phrases),
            min(scores, default=None),
            local_engine="windows" if desktop_zh else None,
        )
    except (OSError, KeyError, ValueError, subprocess.SubprocessError):
        raise OctopError(ErrorCode.VOICE_BROWSER_ONLY, "Windows dictation unavailable") from None
    finally:
        _RECOGNIZER.release()


async def transcribe(audio: bytes, language: str) -> STTResult:
    if len(audio) > MAX_UPLOAD or language not in {"zh-CN", "en-US"}:
        raise OctopError(ErrorCode.SLASH_BAD_ARGS, "unsupported dictation input")
    return await asyncio.to_thread(_recognize, _decode(audio), language)
