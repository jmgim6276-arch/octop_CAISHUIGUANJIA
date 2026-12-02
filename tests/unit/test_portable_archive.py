"""A portable ZIP must retain resources even when its build path exceeds MAX_PATH."""

import importlib.util
import os
import sys
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "desktop/portable/archive.py"


@pytest.mark.parametrize("long_path", [False, True], ids=["unicode", "windows-long-path"])
def test_portable_archive_retains_every_resource(tmp_path, long_path):
    if long_path and sys.platform != "win32":
        pytest.skip("Windows MAX_PATH regression")
    logical_tree = tmp_path / "KXCZ-windows-amd64"
    logical_file = logical_tree / "文档工具" / "schemas" / "schema.xml"
    if long_path:
        # Keep the directory short: the old writer silently skips the long file.
        padding = max(0, 280 - len(str(logical_file)))
        logical_file = logical_file.with_name("schema" + "x" * padding + ".xml")
    tree = Path("\\\\?\\" + str(logical_tree)) if os.name == "nt" else logical_tree
    relative_file = logical_file.relative_to(logical_tree)
    resource = tree / relative_file
    resource.parent.mkdir(parents=True)
    resource.write_bytes(b"<schema>complete</schema>")
    (tree / "empty").mkdir()
    (tree / "README.txt").write_text("portable", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("portable_archive", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    output = tmp_path / "customer.zip"
    module.create_archive(output, logical_tree)
    with zipfile.ZipFile(output) as archive:
        assert (
            archive.read(f"{logical_tree.name}/{relative_file.as_posix()}") == resource.read_bytes()
        )
        assert archive.read(f"{logical_tree.name}/README.txt") == b"portable"
        assert f"{logical_tree.name}/empty/" in archive.namelist()
        assert all(
            not name.startswith(("/", "\\")) and ":" not in name for name in archive.namelist()
        )
