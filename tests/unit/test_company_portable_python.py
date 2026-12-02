"""Bundled skills can use isolated child Python before and after moving the app folder."""

import shutil
import subprocess
import sys
import time
from pathlib import Path


def test_isolated_child_imports_relocatable_packages_and_their_pth_files(tmp_path):
    root = tmp_path / "original-app"
    runtime = root / "runtime"
    subprocess.run(
        [sys.executable, "-m", "venv", "--without-pip", str(runtime)],
        check=True,
        capture_output=True,
        timeout=60,
    )
    executable = Path("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    purelib = Path(
        subprocess.check_output(
            [
                str(runtime / executable),
                "-I",
                "-c",
                "import sysconfig;print(sysconfig.get_path('purelib'))",
            ],
            text=True,
            timeout=15,
        ).strip()
    )
    assert purelib.resolve().is_relative_to(root.resolve())
    template = Path(__file__).resolve().parents[2] / "desktop/portable/templates/sitecustomize.py"
    shutil.copy2(template, purelib / "sitecustomize.py")
    (root / "launch.py").write_text("# app marker", encoding="utf-8")
    packages = root / "packages"
    vendored = packages / "vendored"
    vendored.mkdir(parents=True)
    (packages / "company.pth").write_text("vendored\n", encoding="utf-8")
    module_name = "company_skill_probe_" + "x" * 160
    module_path = vendored / f"{module_name}.py"
    if sys.platform == "win32":
        module_path = Path("\\\\?\\" + str(module_path.resolve()))
    module_path.write_text("value = 'company skill ready'\n", encoding="utf-8")
    (vendored / "payload.txt").write_text("native loader ready", encoding="utf-8")
    (vendored / "native_loader_probe.py").write_text(
        "from pathlib import Path\n"
        "value = (Path(__file__).parent / '..' / 'vendored' / 'payload.txt').read_text()\n",
        encoding="utf-8",
    )

    def verify(location):
        result = subprocess.run(
            [
                str(location / "runtime" / executable),
                "-I",
                "-c",
                f"import importlib;print(importlib.import_module({module_name!r}).value);"
                "import native_loader_probe;print(native_loader_probe.value)",
            ],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert result.stdout.splitlines() == ["company skill ready", "native loader ready"]
        assert "Error in sitecustomize" not in result.stderr

    verify(root)
    moved = tmp_path / "relocated-app"
    assert root.resolve().is_relative_to(tmp_path.resolve())
    assert moved.resolve().is_relative_to(tmp_path.resolve())
    # Windows can briefly deny moving this freshly executed runtime even after
    # the child exits. Retry the same rename; never substitute copying or skip
    # the relocated import assertion. Persistent permission failures still fail.
    deadline = time.monotonic() + 3
    while True:
        try:
            root.rename(moved)
            break
        except PermissionError as exc:
            if sys.platform != "win32" or exc.winerror != 5 or time.monotonic() >= deadline:
                raise
            time.sleep(0.1)
    verify(moved)
