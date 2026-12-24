"""Customer release ZIPs must contain the reviewed speech and license files."""

import hashlib
import runpy
from pathlib import Path
from zipfile import ZipFile

import pytest


def test_offline_pack_uses_pinned_allowlist(tmp_path: Path) -> None:
    tools = runpy.run_path(
        str(Path(__file__).resolve().parents[3] / "desktop/portable/voice_bundle.py")
    )
    files = tools["files"]()
    assert {
        "voice/paraformer/model.int8.onnx",
        "voice/paraformer/tokens.txt",
        "voice/licenses/paraformer/Apache-2.0.txt",
        "voice/licenses/paraformer/MIT.txt",
        "voice/licenses/paraformer/NOTICE.txt",
        "packages/sherpa_onnx/lib/onnxruntime.dll",
    } <= set(files)
    source = tmp_path / "reviewed"
    stage = tmp_path / "stage"
    source.mkdir()
    stage.mkdir()
    (source / "unrelated.key").write_bytes(b"do not include")
    name = "voice/paraformer/tokens.txt"
    item = source / name
    item.parent.mkdir(parents=True)
    item.write_bytes(b"wrong")
    digest = hashlib.sha256(b"fixture").hexdigest()
    tools["stage"].__globals__["files"] = lambda: {name: digest}
    with pytest.raises(ValueError, match="unexpected"):
        tools["stage"](source, stage)
    item.write_bytes(b"fixture")
    tools["stage"](source, stage)
    assert (stage / name).read_bytes() == b"fixture"
    assert not (stage / "unrelated.key").exists()
    archive = tmp_path / "runtime.zip"
    prefix = "KXCZ-windows-amd64/"
    for entry, data, valid in (
        (name, b"fixture", True),
        (name, b"modified", False),
        ("outside", b"fixture", False),
        ("voice/other", b"a", False),
    ):
        with ZipFile(archive, "w") as package:
            package.writestr(prefix + entry, data)
        if valid:
            tools["verify_archive"](archive)
        else:
            with pytest.raises(ValueError):
                tools["verify_archive"](archive)
