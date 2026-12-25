"""Pinned Chinese dictation assets for the Windows customer runtime.

The desktop voice route checks loopback, identity and the selected provider.
All work here runs on its worker thread under the existing single-recording lock.
"""

from __future__ import annotations

import hashlib
import importlib
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from octop.infra.voice.adapters import STTResult

_LOG = logging.getLogger(__name__)
_MODEL = "model.int8.onnx"
_TOKENS = "tokens.txt"
_ASSETS = {
    _MODEL: (223385835, "9ada9127ca5b82320385ac12340eb8b05dee64fd45cf8cf593ec693826ec2fd7"),
    _TOKENS: (75756, "59aba8873a2ed1e122c25fee421e25f283b63290efbde85c1f01a853d83cb6e6"),
}
_RATE = 16000
_BLOCK = _RATE // 50  # 20 ms
_MIN = _RATE * 150 // 1000  # Shorter clips can trigger an invalid decoder shape.
_MAX = _RATE * 18


def _verify(root: Path) -> None:
    for name, (size, digest) in _ASSETS.items():
        path = root / name
        if path.resolve(strict=True) != path or path.stat().st_size != size:
            raise ValueError("invalid local voice file")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError("local voice file changed")


@lru_cache(maxsize=1)
def _load(root: Path) -> Any:
    # No imports of native speech libraries or model I/O on startup or login.
    _verify(root)
    lib = importlib.import_module("sherpa_onnx")
    if lib.__version__ != "2.0.4":
        raise ValueError("incompatible local speech runtime")
    return lib.OfflineRecognizer.from_paraformer(
        paraformer=str(root / _MODEL),
        tokens=str(root / _TOKENS),
        num_threads=2,
        sample_rate=_RATE,
        feature_dim=80,
        provider="cpu",
    )


def _cut(samples: Any) -> int:
    """Split long audio at the quietest short frame near the end of each window."""
    if len(samples) <= _MAX:
        return len(samples)
    start = _MAX - 4 * _RATE
    frames = samples[start:_MAX].reshape(-1, _BLOCK)
    energy = (frames * frames).mean(axis=1)
    cut = start + int(energy.argmin()) * _BLOCK + _BLOCK // 2
    return min(cut, len(samples) - _MIN)


def _only_tone_or_silence(np: Any, chunk: Any) -> bool:
    """Avoid Paraformer's invalid ONNX shape on a sustained single tone."""
    # Test relative spectral concentration, never loudness. Require the same
    # narrow band in every 200 ms window so a quiet phrase after a beep survives.
    width = min(len(chunk), _RATE // 5)
    window = np.hanning(width)
    peak = None
    for offset in range(0, len(chunk), width):
        start = min(offset, len(chunk) - width)
        frame = chunk[start : start + width]
        if frame.min() == frame.max():
            continue
        power = np.abs(np.fft.rfft((frame - frame.mean()) * window)) ** 2
        if peak is None:
            peak = int(power.argmax())
        # Include adjacent bins for leakage and small changes in amplitude.
        if power[max(0, peak - 2) : peak + 3].sum() < 0.95 * power.sum():
            return False
    return True


def _decode(model: Any, pcm: bytes) -> str:
    np = importlib.import_module("numpy")
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    parts = []
    while len(samples):
        end = _cut(samples)
        chunk, samples = samples[:end], samples[end:]
        if len(chunk) < _MIN or _only_tone_or_silence(np, chunk):
            continue
        stream = model.create_stream()
        stream.accept_waveform(_RATE, chunk)
        model.decode_stream(stream)
        text = stream.result.text.strip()
        if text:
            parts.append(text)
    return "，".join(parts)


def recognize(pcm: bytes) -> STTResult | None:
    """None means unavailable. A successful silence result must not be retried."""
    packages = os.environ.get("OCTOP_GREEN_PACKAGES")
    if not packages:
        return None
    try:
        # Locate assets relative to this installation, never the current directory.
        here = Path(__file__).resolve().parents[3]
        if not Path(packages).is_absolute() or Path(packages).resolve() != here:
            return None
        model = _load(here.parent / "voice" / "paraformer")
        return STTResult(_decode(model, pcm), local_engine="paraformer")
    except (
        ImportError,
        OSError,
        ValueError,
        RuntimeError,
        AttributeError,
        TypeError,
        OverflowError,
    ):
        # Never log the recorded bytes, transcript, user paths or native error text.
        _LOG.warning("Local Paraformer unavailable, using Windows offline dictation")
        return None
