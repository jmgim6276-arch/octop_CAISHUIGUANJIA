"""Default Windows dictation is a local-only alternative to Web Speech in WebView2."""

from __future__ import annotations

import io
import subprocess
import wave
from types import SimpleNamespace
from typing import Any

import pytest

from octop.config import OctopConfig
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.voice import windows_stt


def _wav(frames: bytes = bytes(640), rate: int = 16_000) -> bytes:
    stream = io.BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setsampwidth(2)
        wav.setnchannels(1)
        wav.setframerate(rate)
        wav.writeframes(frames)
    return stream.getvalue()


def test_local_dictation_requires_desktop_loopback_and_company_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(windows_stt, "sys", SimpleNamespace(platform="win32"))
    config = OctopConfig(company_auth_mode="client", company_auth_url="https://accounts.test")
    local = "127.0.0.1"
    monkeypatch.delenv("OCTOP_DESKTOP_EXECUTABLE", raising=False)
    monkeypatch.setenv("OCTOP_GREEN_PACKAGES", "/fake/packages")
    assert not windows_stt.enabled(config, local, local)
    monkeypatch.setenv("OCTOP_DESKTOP_EXECUTABLE", "/fake/app")
    assert windows_stt.enabled(config, local, local)
    assert not windows_stt.enabled(config, "10.10.10.1", local)
    assert not windows_stt.enabled(config, local, "remote.example")
    assert not windows_stt.enabled(OctopConfig(), local, local)
    assert not windows_stt.enabled(
        OctopConfig(
            company_auth_mode="client",
            company_auth_url="https://accounts.test",
            bind_host="0.0.0.0",
        ),
        local,
        local,
    )
    monkeypatch.setattr(windows_stt, "sys", SimpleNamespace(platform="linux"))
    assert not windows_stt.enabled(config, local, local)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("audio", "language"),
    [
        (b"not a wave", "zh-CN"),
        (_wav(rate=48_000), "zh-CN"),
        (_wav()[:-5], "zh-CN"),
        (_wav(), "unknown language"),
        (_wav(b""), "en-US"),
        (b"too long", "zh-CN"),
    ],
)
async def test_invalid_audio_never_reaches_recognizer(
    monkeypatch: pytest.MonkeyPatch, audio: bytes, language: str
) -> None:
    if audio == b"too long":
        audio = _wav(bytes(2 * 16_000 * 120 + 2))
    monkeypatch.setattr(windows_stt, "_recognize", lambda *_: pytest.fail("launched recognizer"))
    with pytest.raises(OctopError) as error:
        await windows_stt.transcribe(audio, language)
    assert error.value.code == ErrorCode.SLASH_BAD_ARGS


@pytest.mark.asyncio
async def test_windows_engine_only_receives_pcm_over_private_pipe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pcm = b"private audio stream"
    monkeypatch.setenv("SYSTEMROOT", "fake")
    calls: list[list[str]] = []

    def recognize(cmd: list[str], **kwargs: Any) -> SimpleNamespace:
        calls.append(cmd)
        assert kwargs["input"][1:] == pcm
        assert "private audio" not in str(cmd)
        assert kwargs["timeout"] > 0
        if kwargs["input"][0] == 1:
            return SimpleNamespace(stdout=b"hello\ntext\n")
        return SimpleNamespace(stdout="你好\n查询发票\n".encode())

    monkeypatch.setattr(windows_stt.subprocess, "run", recognize)
    assert await windows_stt.transcribe(_wav(pcm), "zh-CN") == "你好，查询发票"
    assert await windows_stt.transcribe(_wav(pcm), "en-US") == "hello text"
    assert calls[0] == calls[1]


@pytest.mark.asyncio
async def test_windows_timeout_releases_engine_and_does_not_disclose_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SYSTEMROOT", "fake")

    def timed_out(*_: Any, **kwargs: Any) -> None:
        raise subprocess.TimeoutExpired("engine", 10, output=b"sensitive")

    monkeypatch.setattr(windows_stt.subprocess, "run", timed_out)
    for _ in range(2):
        with pytest.raises(OctopError) as error:
            await windows_stt.transcribe(_wav(), "zh-CN")
        assert error.value.code == ErrorCode.VOICE_BROWSER_ONLY
        assert "sensitive" not in str(error.value)
