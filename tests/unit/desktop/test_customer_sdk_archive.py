"""Windows customer media keeps Feishu importable without unpacking thousands of files."""

import io
import runpy
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

archive = runpy.run_path(str(Path(__file__).resolve().parents[3] / "desktop/portable/archive.py"))


def test_customer_sdk_imports_from_relocated_package_without_installing_modules(tmp_path):
    tree = tmp_path / "KXCZ-windows-amd64"
    pkg = tree / "packages"
    sdk = pkg / "lark_oapi"
    (sdk / "api").mkdir(parents=True)
    (sdk / "__init__.py").write_text("from .api import VALUE\n")
    (sdk / "api/__init__.py").write_text("VALUE = 'offline'\n")
    (pkg / "other.py").write_text("OTHER = 1\n")
    target = tmp_path / "runtime.zip"
    archive["create_archive"](target, tree, bundle_feishu=True)
    with ZipFile(target) as z:
        assert not any("lark_oapi/" in path for path in z.namelist())
        assert f"{tree.name}/packages/other.py" in z.namelist()
        z.extractall(tmp_path / "财税 管家")
    # The entry point and bundled subprocesses both use site.addsitedir.
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-c",
            "import site,sys;site.addsitedir(sys.argv[1]);import lark_oapi;"
            "assert lark_oapi.VALUE=='offline' and '.zip' in lark_oapi.__file__",
            str(tmp_path / "财税 管家" / tree.name / "packages"),
        ],
        check=True,
    )
    archive["create_archive"](target, tree)
    with ZipFile(target) as z:
        assert f"{tree.name}/packages/lark_oapi/api/__init__.py" in z.namelist()


@pytest.mark.parametrize(
    "unexpected", ["native.pyd", "assets.json", "__pycache__/orphan.cpython-312.pyc"]
)
def test_customer_does_not_silently_drop_unknown_sdk_inputs(tmp_path, unexpected):
    tree = tmp_path / "KXCZ-windows-amd64"
    sdk = tree / "packages/lark_oapi"
    path = sdk / unexpected
    path.parent.mkdir(parents=True)
    (sdk / "__init__.py").write_text("")
    path.write_bytes(b"dependency")
    with pytest.raises(ValueError, match="Feishu SDK"):
        archive["create_archive"](tmp_path / "out.zip", tree, bundle_feishu=True)


def test_customer_skips_rebuildable_sdk_caches_and_preserves_metadata(tmp_path):
    tree = tmp_path / "KXCZ-windows-amd64"
    sdk = tree / "packages/lark_oapi"
    cache = sdk / "__pycache__"
    cache.mkdir(parents=True)
    (cache / "__init__.cpython-312.pyc").write_bytes(b"old build")
    (sdk / "__init__.py").write_bytes(b"SDK = 1")
    dist = sdk.with_name("lark_oapi-1.dist-info")
    dist.mkdir()
    (dist / "LICENSE").write_bytes(b"notice")
    target = tmp_path / "out.zip"
    archive["create_archive"](target, tree, bundle_feishu=True)
    with ZipFile(target) as z:
        assert z.read(f"{tree.name}/packages/{dist.name}/LICENSE") == b"notice"
        with ZipFile(io.BytesIO(z.read(f"{tree.name}/packages/kxcz-feishu.zip"))) as inner:
            assert inner.namelist() == ["lark_oapi/__init__.py"]
            assert inner.read("lark_oapi/__init__.py") == b"SDK = 1"
