"""Exercise the real NSIS payload handoff with disposable, non-installing stubs."""

import os
import shutil
import subprocess
from pathlib import Path
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "desktop/src/build/windows/nsis/project.nsi"
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows NSIS staging")

_HEADER = """Unicode true
SetCompressor lzma
RequestExecutionLevel user
SilentInstall silent
Name "Stage QA"
!include "FileFunc.nsh"
!include "LogicLib.nsh"
"""
_CHILD = r"""
OutFile "fixture.exe"
Section
    FileOpen $0 "$EXEDIR\invoked.txt" w
    FileWriteUTF16LE $0 "$CMDLINE"
    FileClose $0
    IfFileExists "$EXEDIR\filename-failure" 0 +3
    SetErrorLevel 234
    Quit
    IfFileExists "$EXEDIR\prepare-failure" 0 +3
    SetErrorLevel 1
    Quit
    SetErrorLevel 0
SectionEnd
"""
_DEFINES = r"""
OutFile "stage.exe"
!define PRODUCT_EXECUTABLE "KXCZ.exe"
!define ARG_PORTABLE_ZIP "fixture.zip"
!define KXCZ_CUSTOMER_V2
!macro wails.files
    File "/oname=KXCZ.exe" "fixture.exe"
!macroend
"""


def _compile(folder: Path, script: str) -> None:
    compiler = shutil.which("makensis") or str(ROOT / ".tools/nsis-3.13/makensis.exe")
    if not Path(compiler).is_file():
        pytest.skip("NSIS required for staging fixture")
    (folder / "qa.nsi").write_text(_HEADER + script, encoding="utf-8")
    subprocess.run(
        [compiler, "/V1", "/INPUTCHARSET", "UTF8", "qa.nsi"],
        cwd=folder,
        check=True,
        timeout=45,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def _stage(folder: Path, failure: str, *, direct: bool = False) -> Path:
    source = SOURCE.read_text("utf-8")
    init = source.index("Function .onInit")
    functions = source[source.index("Var UpdateBackup") : init]
    setup = source[init : source.index("    !ifndef KXCZ_CUSTOMER_V2", init)] + "FunctionEnd\n"
    start = source.index(
        "    !ifdef ARG_PORTABLE_ZIP", source.index("!insertmacro wails.webview2runtime")
    )
    handoff = source[start : source.index("    CreateShortcut", start)]
    # The test wrapper cannot run the original app, write registry keys or make shortcuts.
    assert "WriteReg" not in functions + handoff and "CreateShortcut" not in handoff
    handoff = handoff.replace(
        "    ExecWait ",
        '    StrCmp $OUTDIR $INSTDIR +2\n    Abort "wrong activation directory"\n    ExecWait ',
    )
    if direct:
        # Fail if the archive was written even temporarily. Check before backup.
        handoff = handoff.replace(
            "    Call BackupProgram",
            r'    IfFileExists "$PayloadStage\KXCZ-runtime.zip" stage_failed 0'
            + "\n    Call BackupProgram",
        )
    if failure == "launch":
        handoff = handoff.replace(
            r'${PRODUCT_EXECUTABLE}" --prepare-runtime', r'missing.exe" --prepare-runtime'
        )
        assert "missing.exe" in handoff
    if failure == "write":
        where = "    !insertmacro wails.files" if direct else "    SetCompress auto"
        handoff = handoff.replace(where, where + "\n    SetErrors", 1)
    if failure == "space" or direct:
        # Exactly 1024 MiB fails by 16 KiB in direct mode. The full estimated
        # requirement succeeds, independent of the test machine's free space.
        available = (1024 * 1024 + 16) * 1024
        if failure == "space":
            available = 1024 * 1024 * 1024 if direct else 1
        handoff = handoff.replace(
            "        System::Int64Op $0 / 1024",
            f"        StrCpy $0 {available}\n        System::Int64Op $0 / 1024",
        )
    if failure == "activate":
        handoff = handoff.replace(
            "    Call BackupProgram\n",
            "    Call BackupProgram\n" + r'    Delete "$PayloadStage\${PRODUCT_EXECUTABLE}"' + "\n",
        )
    _compile(folder, _CHILD)
    with ZipFile(folder / "fixture.zip", "w") as package:
        package.writestr("stub.txt", "isolated")
    _compile(
        folder,
        _DEFINES
        + ("!define KXCZ_DIRECT_RUNTIME\n" if direct else "")
        + "!define KXCZ_PACKAGE_KIB 0x00000010\n"
        + functions
        + setup
        + "\nSection\n"
        + (
            '    SectionGetSize 0 $9\n    StrCmp $9 1048592 +2\n    Abort "wrong disk estimate"\n'
            if direct
            else ""
        )
        + r'    StrCpy $INSTDIR "$EXEDIR\安装 目录"'
        + "\n    AddSize ${KXCZ_PACKAGE_KIB}\n"
        + handoff
        + "\nSectionEnd\n",
    )
    return folder / "stage.exe"


def _active(folder: Path, *, prior: bool) -> Path:
    root = folder / "安装 目录"
    backup = root / ".kxcz-previous-1"
    backup.mkdir(parents=True)
    (root / ".kxcz-rollback").write_bytes(b".kxcz-previous-1")
    (backup / "KXCZ.exe").write_bytes(b"older")
    (root / "KXCZ-runtime.zip").write_bytes(b"unrelated")
    if prior:
        (root / "KXCZ.exe").write_bytes(b"active")
        (root / "portable").mkdir()
        (root / "portable/runtime-build.txt").write_bytes(b"active")
    return root


def _run(exe: Path) -> int:
    return subprocess.run(
        [str(exe), "/S"],
        cwd=exe.parent,
        check=False,
        timeout=45,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ).returncode


@pytest.mark.parametrize("direct", [False, True])
@pytest.mark.parametrize("prior", [False, True])
@pytest.mark.parametrize(
    ("failure", "code"),
    [
        ("filename-failure", 234),
        ("prepare-failure", 1),
        ("launch", 1),
        ("activate", 1),
        ("write", 1),
        ("space", 112),
    ],
)
def test_stage_failure(tmp_path: Path, failure: str, code: int, prior: bool, direct: bool) -> None:
    exe = _stage(tmp_path, failure, direct=direct)
    root = _active(tmp_path, prior=prior)
    (root / failure).touch()
    assert _run(exe) == code
    assert not list(root.glob(".kxcz-stage-*"))
    assert (root / "KXCZ-runtime.zip").read_bytes() == b"unrelated"
    assert (root / ".kxcz-previous-1/KXCZ.exe").read_bytes() == b"older"
    if prior:
        assert (root / "KXCZ.exe").read_bytes() == b"active"
        assert (root / "portable/runtime-build.txt").read_bytes() == b"active"
    else:
        assert not (root / "KXCZ.exe").exists()
    if not prior or failure in {"write", "space"}:
        assert (root / ".kxcz-rollback").read_bytes() == b".kxcz-previous-1"
        assert not (root / ".kxcz-previous-2").exists()
    assert (root / "invoked.txt").exists() == (failure in {"filename-failure", "prepare-failure"})


@pytest.mark.parametrize("direct", [False, True])
def test_stage_success(tmp_path: Path, direct: bool) -> None:
    exe = _stage(tmp_path, "none", direct=direct)
    # Direct reads depend on an uncompressed NSIS data block in both builds.
    payload = (tmp_path / "fixture.zip").read_bytes()
    assert exe.read_bytes().count(len(payload).to_bytes(4, "little") + payload) == 1
    root = _active(tmp_path, prior=True)
    assert _run(exe) == 0
    assert (root / "KXCZ.exe").read_bytes() == (tmp_path / "fixture.exe").read_bytes()
    assert (root / ".kxcz-previous-2/KXCZ.exe").read_bytes() == b"active"
    assert (root / ".kxcz-previous-2/portable/runtime-build.txt").read_bytes() == b"active"
    assert (root / ".kxcz-rollback").read_bytes() == b".kxcz-previous-2"
    assert (root / "KXCZ-runtime.zip").read_bytes() == b"unrelated"
    arguments = (root / "invoked.txt").read_text("utf-16-le")
    if direct:
        assert f'--prepare-runtime "{exe}"' in arguments and "KXCZ-runtime.zip" not in arguments
    else:
        assert '--prepare-runtime "' + str(root / ".kxcz-stage-") in arguments
    assert not list(root.glob(".kxcz-stage-*"))


def test_stage_failed_backup_cleans_only_claimed_stage(tmp_path: Path) -> None:
    exe = _stage(tmp_path, "none")
    root = _active(tmp_path, prior=True)
    foreign = root / ".kxcz-stage-other"
    foreign.mkdir()
    (foreign / "KXCZ.exe").write_bytes(b"unrelated")
    with (root / "KXCZ.exe").open("rb"):
        assert _run(exe) == 1
    assert list(root.glob(".kxcz-stage-*")) == [foreign]
    assert (foreign / "KXCZ.exe").read_bytes() == b"unrelated"
    assert (root / "KXCZ.exe").read_bytes() == b"active"
    assert (root / "portable/runtime-build.txt").read_bytes() == b"active"
    assert (root / ".kxcz-rollback").read_bytes() == b".kxcz-previous-1"
    assert not (root / "invoked.txt").exists()
