"""Compile the real NSIS backup functions against disposable installation files."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
NSIS = ROOT / "desktop/src/build/windows/nsis"
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows NSIS execution")


@pytest.fixture
def rollback_fixture(tmp_path: Path) -> tuple[Path, Path]:
    compiler = shutil.which("makensis") or str(ROOT / ".tools/nsis-3.13/makensis.exe")
    if not Path(compiler).is_file():
        pytest.skip("NSIS is required for the real rollback regression")
    source = (NSIS / "project.nsi").read_text(encoding="utf-8")
    functions = source[source.index("Var UpdateBackup") : source.index("Function .onInit")]
    assert "Function BackupProgram" in functions and "Function RestoreProgram" in functions
    install = tmp_path.resolve() / "升级 with spaces"
    install.mkdir()
    script = tmp_path / "probe.nsi"
    script.write_text(
        "Unicode true\nRequestExecutionLevel user\nSilentInstall silent\n"
        'Name "Rollback QA"\nOutFile "probe.exe"\n!include "FileFunc.nsh"\n'
        '!define PRODUCT_EXECUTABLE "KXCZ.exe"\n'
        + functions
        + r"""
Section
    StrCpy $INSTDIR "$EXEDIR\升级 with spaces"
    IfFileExists "$INSTDIR\restore-now" 0 backup
    Call RestoreProgram
    SetErrorLevel 0
    Quit
    backup:
    Call BackupProgram
SectionEnd
""",
        encoding="utf-8",
    )
    subprocess.run(
        [compiler, "/V1", "/INPUTCHARSET", "UTF8", script.name],
        cwd=tmp_path,
        check=True,
        timeout=45,
    )
    for directory, value in [(install, b"active"), (install / ".kxcz-previous-1", b"prior")]:
        (directory / "portable").mkdir(parents=True)
        (directory / "KXCZ.exe").write_bytes(value)
        (directory / "portable/runtime-build.txt").write_bytes(value)
    (install / ".kxcz-rollback").write_bytes(b".kxcz-previous-1")
    return tmp_path / "probe.exe", install


def _run(exe: Path) -> int:
    return subprocess.run([str(exe), "/S"], cwd=exe.parent, check=False, timeout=45).returncode


@pytest.mark.parametrize("locked", ["KXCZ.exe", ".kxcz-rollback"])
def test_failed_backup_keeps_last_rollback(
    rollback_fixture: tuple[Path, Path], locked: str
) -> None:
    exe, install = rollback_fixture
    # A Windows file handle without delete sharing prevents rename/replacement.
    with (install / locked).open("rb"):
        assert _run(exe) != 0
    assert (install / "KXCZ.exe").read_bytes() == b"active"
    assert (install / "portable/runtime-build.txt").read_bytes() == b"active"
    assert (install / ".kxcz-rollback").read_bytes() == b".kxcz-previous-1"
    assert not (install / ".kxcz-previous-2").exists()
    (install / "restore-now").touch()
    assert _run(exe) == 0
    assert (install / "KXCZ.exe").read_bytes() == b"prior"
    assert (install / "portable/runtime-build.txt").read_bytes() == b"prior"


def test_successful_backup_switches_rollback(rollback_fixture: tuple[Path, Path]) -> None:
    exe, install = rollback_fixture
    assert _run(exe) == 0
    assert (install / ".kxcz-rollback").read_bytes() == b".kxcz-previous-2"
    assert (install / ".kxcz-previous-2/KXCZ.exe").read_bytes() == b"active"
    assert (install / ".kxcz-previous-2/portable/runtime-build.txt").read_bytes() == b"active"
    assert (install / ".kxcz-previous-1/KXCZ.exe").read_bytes() == b"prior"
    (install / "restore-now").touch()
    assert _run(exe) == 0
    assert (install / "KXCZ.exe").read_bytes() == b"active"
    assert (install / "portable/runtime-build.txt").read_bytes() == b"active"


@pytest.mark.parametrize("locked", ["KXCZ.exe", "portable/runtime-build.txt"])
def test_failed_restore_preserves_consistent_program(
    rollback_fixture: tuple[Path, Path], locked: str
) -> None:
    exe, install = rollback_fixture
    old = install / ".kxcz-previous-1"
    (install / "restore-now").touch()
    with (install / locked).open("rb"):
        assert _run(exe) != 0
    assert (install / "KXCZ.exe").read_bytes() == b"active"
    assert (install / "portable/runtime-build.txt").read_bytes() == b"active"
    assert (old / "KXCZ.exe").read_bytes() == b"prior"
    assert (old / "portable/runtime-build.txt").read_bytes() == b"prior"
    assert _run(exe) == 0
    assert (install / "KXCZ.exe").read_bytes() == b"prior"
    assert (install / "portable/runtime-build.txt").read_bytes() == b"prior"


def test_restore_retries_short_runtime_lock(rollback_fixture: tuple[Path, Path]) -> None:
    import time

    exe, install = rollback_fixture
    old = install / ".kxcz-previous-1"
    (install / "restore-now").touch()
    with (install / "portable/runtime-build.txt").open("rb"):
        process = subprocess.Popen([str(exe), "/S"], cwd=exe.parent)
        deadline = time.monotonic() + 30
        while (
            not (old / "failed-KXCZ.exe").exists()
            and process.poll() is None
            and time.monotonic() < deadline
        ):
            time.sleep(0.02)
        time.sleep(0.30)
    assert process.wait(timeout=20) == 0
    assert (install / "KXCZ.exe").read_bytes() == b"prior"
    assert (install / "portable/runtime-build.txt").read_bytes() == b"prior"
