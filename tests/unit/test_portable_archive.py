"""A portable ZIP must retain resources even when its build path exceeds MAX_PATH."""

import importlib.util
import os
import subprocess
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


@pytest.fixture
def frozen_tools(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("portable_archive", SCRIPT)
    assert spec is not None and spec.loader is not None
    archive = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(archive)
    tree = tmp_path / "KXCZ-windows-amd64"
    files = {
        "small/__init__.py": b"from .api.module import VALUE",
        "small/api/module.py": b"VALUE = 42",
        "small/py.typed": b"",
        "small/assets/data.txt": b"tool data",
        "pandas/tests/test_file.py": b"test",
        "numpy/random/tests/sample.csv": b"1,2\n",
    }
    for folder, names in (
        ("_TOOL_PINS", ["small"]),
        ("_TEST_PINS", ["pandas/tests", "numpy/random/tests"]),
    ):
        pins = {
            name: archive._group_digest(
                {k: v for k, v in files.items() if k.startswith(name + "/")}
            )
            for name in names
        }
        monkeypatch.setattr(archive, folder, pins)
    for name, data in files.items():
        member = tree / "packages" / name
        member.parent.mkdir(parents=True, exist_ok=True)
        member.write_bytes(data)
    return archive, tree, files


def test_tools_relocated_preserve_resources_and_keep_test_data_off_path(tmp_path, frozen_tools):
    archive, tree, files = frozen_tools
    pkg = tree / "packages"
    keep = [
        "pandas/testing.py",
        "pandas/_testing/index.py",
        "numpy/testing/__init__.py",
        "numpy/native.pyd",
        "small-1.dist-info/licenses/LICENSE",
        "small-1.dist-info/METADATA",
    ]
    for name in keep:
        (pkg / name).parent.mkdir(parents=True, exist_ok=True)
        (pkg / name).write_bytes(b"retained")
    (pkg / "small/__pycache__").mkdir()
    (pkg / "small/__pycache__/__init__.cpython-312.pyc").write_bytes(b"regenerate")
    output = tmp_path / "runtime.zip"
    archive.create_archive(output, tree, bundle_tools=True)
    target = tmp_path / "移动 目录"
    with zipfile.ZipFile(output) as outer:
        outer.extractall(target)
    installed = target / tree.name / "packages"
    for name in keep:
        assert (installed / name).read_bytes() == b"retained"
    assert not (installed / "small").exists()
    assert not (installed / "numpy/random/tests").exists()
    assert (installed / "kxcz-tools.pth").read_bytes() == b"kxcz-tools.zip\n"
    for tests, leaf in ((False, "kxcz-tools.zip"), (True, "kxcz-upstream-tests.zip")):
        with zipfile.ZipFile(installed / leaf) as inner:
            restored = {k: inner.read(k) for k in inner.namelist() if not k.endswith("/")}
            assert restored == {k: v for k, v in files.items() if ("/tests/" in k) == tests}
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-S",
            "-c",
            "import site,sys,importlib.resources as r;site.addsitedir(sys.argv[1]);"
            "import small;assert small.VALUE==42 and 'kxcz-tools.zip' in small.__file__;"
            "assert r.files(small).joinpath('assets/data.txt').read_bytes()==b'tool data';"
            "assert not any('upstream-tests' in path for path in sys.path)",
            str(installed),
        ],
        check=True,
    )

    archive.create_archive(output, tree)
    with zipfile.ZipFile(output) as default:
        assert all(default.read(f"{tree.name}/packages/{k}") == v for k, v in files.items())
        assert not any("kxcz-tools" in name for name in default.namelist())


@pytest.mark.parametrize(
    "member",
    [
        "small/__init__.py",
        "small/module.pyd",
        "small/assets/unreviewed.json",
        "small/__pycache__/orphan.cpython-312.pyc",
        "pandas/tests/new.py",
        "numpy/unreviewed/tests/sample.py",
        "KXCZ-TOOLS.ZIP",
        "kxcz-tools.pth",
        "kxcz-upstream-tests.zip",
    ],
)
def test_bundle_tools_rejects_changes_to_reviewed_layout(tmp_path, frozen_tools, member):
    archive, tree, _ = frozen_tools
    unexpected = tree / "packages" / member
    unexpected.parent.mkdir(parents=True, exist_ok=True)
    unexpected.write_bytes(b"changed")
    with pytest.raises(ValueError):
        archive.create_archive(tmp_path / "out.zip", tree, bundle_tools=True)


def test_customer_archive_omits_only_rebuildable_python_caches(tmp_path, frozen_tools):
    archive, tree, _ = frozen_tools
    roots = ("packages/other", "runtime/Lib/app", "tax-advisor/program")
    for root in roots:
        folder = tree / root
        cache = folder / "__pycache__"
        cache.mkdir(parents=True)
        (folder / "present.py").write_bytes(b"VALUE=42")
        for name in ("present.cpython-312.pyc", "orphan.cpython-312.pyc", "extra.pyc", "asset"):
            (cache / name).write_bytes(b"kept")
    for enabled in (False, True):
        output = tmp_path / f"customer-{enabled}.zip"
        archive.create_archive(output, tree, bundle_tools=enabled)
        with zipfile.ZipFile(output) as z:
            for root in roots:
                base = f"{tree.name}/{root}/"
                assert z.read(base + "present.py") == b"VALUE=42"
                cache = base + "__pycache__/"
                for name in ("orphan.cpython-312.pyc", "extra.pyc", "asset"):
                    assert z.read(cache + name) == b"kept"
                assert (cache + "present.cpython-312.pyc" in z.namelist()) == (
                    not enabled or root == "tax-advisor/program"
                )


@pytest.mark.parametrize("path", ["small/py.typed", "numpy/random/tests/sample.csv"])
def test_bundle_tools_rejects_missing_file_or_group(tmp_path, frozen_tools, path):
    archive, tree, _ = frozen_tools
    (tree / "packages" / path).unlink()
    with pytest.raises(ValueError, match="inventory changed"):
        archive.create_archive(tmp_path / "out.zip", tree, bundle_tools=True)
