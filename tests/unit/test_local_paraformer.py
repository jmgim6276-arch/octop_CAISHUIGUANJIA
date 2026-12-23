"""The Windows customer bundle uses the pinned offline model before System.Speech."""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from octop.infra.errors import OctopError
from octop.infra.voice import paraformer, windows_stt
from octop.infra.voice.adapters import STTResult


@pytest.fixture
def local(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    packages = tmp_path / "财税 管家" / "packages"
    module = packages / "octop/infra/voice/paraformer.py"
    module.parent.mkdir(parents=True)
    monkeypatch.setattr(paraformer, "__file__", str(module))
    monkeypatch.setenv("OCTOP_GREEN_PACKAGES", str(packages))
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path))
    voice = packages.parent / "voice/paraformer"
    voice.mkdir(parents=True)
    for name in paraformer._ASSETS:
        (voice / name).write_bytes(b"test")
        monkeypatch.setitem(paraformer._ASSETS, name, (4, hashlib.sha256(b"test").hexdigest()))
    return voice


def test_prefers_pinned_cpu_model_and_reuses_it(
    local: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loads = []

    def load(**kwargs: Any) -> object:
        loads.append(kwargs)
        return object()

    lib = SimpleNamespace(
        __version__="2.0.4", OfflineRecognizer=SimpleNamespace(from_paraformer=load)
    )
    monkeypatch.setattr(paraformer, "importlib", SimpleNamespace(import_module=lambda _: lib))
    monkeypatch.setattr(
        paraformer, "_decode", lambda model, pcm: "十二万三千元" if any(pcm) else ""
    )
    monkeypatch.setattr(
        windows_stt.subprocess, "run", lambda *_a, **_kw: pytest.fail("used backup")
    )
    for pcm, text in [(b"12", "十二万三千元"), (bytes(1200), "")]:
        assert windows_stt._recognize(pcm, "zh-CN") == STTResult(text, local_engine="paraformer")
    assert len(loads) == 1
    assert loads[0]["provider"] == "cpu" and loads[0]["paraformer"] == str(
        local / "model.int8.onnx"
    )


@pytest.mark.parametrize("reason", ["missing", "same_size_corrupt", "bad_path", "native_failure"])
def test_failure_uses_local_pipe_only(
    local: Path, monkeypatch: pytest.MonkeyPatch, reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    token = local / "tokens.txt"
    if reason == "missing":
        token.unlink()
    if reason == "same_size_corrupt":
        token.write_bytes(b"oops")
    if reason == "bad_path":
        monkeypatch.setenv("OCTOP_GREEN_PACKAGES", "untrusted")

    def fake_import(name: str) -> None:
        assert reason == "native_failure"
        raise ImportError("sensitive exception")

    monkeypatch.setattr(paraformer, "importlib", SimpleNamespace(import_module=fake_import))

    def system(*args: Any, **kwargs: Any) -> SimpleNamespace:
        assert kwargs["input"] == bytes(1) + b"private!"
        return SimpleNamespace(stdout=b'{"text":"draft","confidence":0.92}')

    monkeypatch.setattr(windows_stt.subprocess, "run", system)
    assert windows_stt._recognize(b"private!", "zh-CN") == STTResult("draft", 0.92, "windows")
    assert all(t not in caplog.text for t in ("private!", "draft", "sensitive exception"))


def test_long_audio_preserves_samples_and_limits_window(monkeypatch: pytest.MonkeyPatch) -> None:
    np = pytest.importorskip("numpy")
    audio = np.random.default_rng(0).integers(-12000, 12000, 16_000 * 120).astype("<i2")
    audio[16_000 * 15 : 16_000 * 16] = 0
    chunks = []

    def accept(rate: int, wave: Any) -> None:
        assert rate == 16000
        chunks.append(wave)

    model = SimpleNamespace(
        create_stream=lambda: SimpleNamespace(
            accept_waveform=accept, result=SimpleNamespace(text="语音")
        ),
        decode_stream=lambda s: None,
    )
    text = paraformer._decode(model, audio.tobytes())
    assert len(chunks) == text.count("语音") >= 7
    assert 15 * 16000 <= len(chunks[0]) < 16 * 16000
    assert all(len(c) <= 18 * 16000 for c in chunks)
    np.testing.assert_array_equal(np.concatenate(chunks) * 32768, audio)
    # A quiet final frame must not leave a short, discarded tail.
    chunks.clear()
    audio = audio[: 18 * 16000 + 1].copy()
    audio[15 * 16000 : 16 * 16000] = 1
    audio[-321:-1] = 0
    assert paraformer._decode(model, audio.tobytes()) == "语音，语音"
    np.testing.assert_array_equal(np.concatenate(chunks) * 32768, audio)
    assert paraformer._decode(model, bytes(16000)) == ""
    assert paraformer._decode(model, bytes(200)) == ""


@pytest.mark.parametrize("level, hz", [(12, 345), (1000, 440)])
def test_non_speech_never_reaches_native_decoder(
    local: Path, monkeypatch: pytest.MonkeyPatch, level: int, hz: int
) -> None:
    np = pytest.importorskip("numpy")
    t = np.arange(16_000) / 16_000
    tone = (level * np.sin(2 * np.pi * hz * t)).astype("<i2")
    modulated = (tone * (0.6 + 0.4 * np.cos(2 * np.pi * 3 * t))).astype("<i2")
    model = SimpleNamespace(create_stream=lambda: pytest.fail("decoded non-speech"))
    monkeypatch.setattr(paraformer, "_load", lambda _: model)
    monkeypatch.setattr(windows_stt.subprocess, "run", lambda *_a, **_kw: pytest.fail("backup"))
    for pcm in (tone.tobytes(), modulated.tobytes(), b"", bytes(32000), b"\x01\x00" * 16000):
        assert windows_stt._recognize(pcm, "zh-CN") == STTResult("", local_engine="paraformer")


def test_quiet_audio_survives_empty_result_and_native_failure(
    local: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    np = pytest.importorskip("numpy")
    quiet = np.random.default_rng(1).integers(-4, 5, 16000)
    beep = (1000 * np.sin(2 * np.pi * 440 * np.arange(16000) / 16000)).astype("<i2")
    audio = np.concatenate([beep, quiet]).astype("<i2")
    results = iter(["", RuntimeError("native failure"), "轻声中文"])

    def accept(rate: int, wave: Any) -> None:
        assert rate == 16000
        np.testing.assert_array_equal(wave * 32768, audio)

    def decode(stream: Any) -> None:
        result = next(results)
        if isinstance(result, RuntimeError):
            raise result
        stream.result = SimpleNamespace(text=result)

    model = SimpleNamespace(
        create_stream=lambda: SimpleNamespace(accept_waveform=accept), decode_stream=decode
    )
    monkeypatch.setattr(paraformer, "_load", lambda _: model)
    monkeypatch.setattr(
        windows_stt.subprocess, "run", lambda *_a, **_kw: SimpleNamespace(stdout=b"")
    )
    short = quiet[:2240].astype("<i2").tobytes()
    assert windows_stt._recognize(short, "zh-CN") == STTResult("", local_engine="paraformer")
    pcm = audio.tobytes()
    for expected in (
        STTResult("", local_engine="paraformer"),
        STTResult("", local_engine="windows"),
        STTResult("轻声中文", local_engine="paraformer"),
    ):
        assert windows_stt._recognize(pcm, "zh-CN") == expected


def test_busy_does_not_run_concurrent_model(local: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paraformer, "recognize", lambda _: pytest.fail("overlap"))
    with windows_stt._RECOGNIZER, pytest.raises(OctopError):
        windows_stt._recognize(b"sample", "zh-CN")
