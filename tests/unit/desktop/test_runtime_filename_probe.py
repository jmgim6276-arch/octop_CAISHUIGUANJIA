"""Packaging hints are generated from nested directory entries, not business payloads."""

import hashlib
import io
import json
import runpy
from pathlib import Path
from zipfile import ZipFile

import pytest

_HELPER = Path(__file__).resolve().parents[3] / "desktop/portable/runtime_id.py"
_probe = runpy.run_path(str(_HELPER))["content_probe"]


def _sample(path: Path, names: list[str], *, mismatch: bool = False) -> None:
    data = io.BytesIO()
    with ZipFile(data, "w") as inner:
        for name in names:
            inner.writestr(name, b"demo")
    content = data.getvalue()
    prefix = "KXCZ-windows-amd64/company-content/"
    release = {
        "size": len(content),
        "sha256": "0" * 64 if mismatch else hashlib.sha256(content).hexdigest(),
    }
    with ZipFile(path, "w") as runtime:
        runtime.writestr(prefix + "content.zip", content)
        runtime.writestr(prefix + "release.json", json.dumps({"release": release}))


def test_runtime_probe_uses_longest_component(tmp_path: Path) -> None:
    archive = tmp_path / "sample.zip"
    _sample(
        archive,
        ["层/" + "测" * 30 + ".docx", "档" * 43 + "abcde.docx", "册" * 25 + "/item.md"],
    )
    assert _probe(archive) == "3" * 43 + "1" * 10


def test_runtime_probe_skips_short_and_unbundled_names(tmp_path: Path) -> None:
    archive = tmp_path / "sample.zip"
    with ZipFile(archive, "w") as runtime:
        runtime.writestr("KXCZ-windows-amd64/launch.py", b"")
    assert _probe(archive) == ""
    _sample(archive, ["文" * 20 + ".txt", "文" * 16 + "/" + "件" * 16, "a" * 151])
    assert _probe(archive) == ""


def test_runtime_probe_rejects_mismatched_release(tmp_path: Path) -> None:
    archive = tmp_path / "sample.zip"
    _sample(archive, ["file.txt"], mismatch=True)
    with pytest.raises(ValueError, match="digest changed"):
        _probe(archive)
