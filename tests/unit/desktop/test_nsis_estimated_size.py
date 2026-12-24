"""Preprocess NSIS with fixture input only. Never build or launch an installer."""

import os
import shutil
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[3]
NSIS = ROOT / "desktop/src/build/windows/nsis"
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows NSIS preprocessor")


def _preprocess(tmp_path: Path, *defines: str) -> subprocess.CompletedProcess[str]:
    compiler = shutil.which("makensis") or str(ROOT / ".tools/nsis-3.13/makensis.exe")
    if not Path(compiler).is_file():
        pytest.skip("NSIS is required to preprocess the uninstaller macro")
    script = tmp_path / "probe.nsi"
    script.write_text(
        f'Unicode true\n!include "{NSIS / "wails_tools.nsh"}"\n'
        "Var UpdateBackup\nSection\n!insertmacro wails.writeUninstaller\nSectionEnd\n",
        encoding="utf-8",
    )
    return subprocess.run(
        [
            compiler,
            "/V2",
            "/PPO",
            "/INPUTCHARSET",
            "UTF8",
            "/OUTPUTCHARSET",
            "UTF8",
            *(f"/D{flag}" for flag in defines),
            str(script),
        ],
        cwd=tmp_path,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=60,
    )


@pytest.mark.parametrize("payload_bytes, expected", [(3071, "0x00000004"), (3072, "0x00000005")])
def test_customer_size_uses_expanded_bytes_plus_program(
    tmp_path: Path, payload_bytes: int, expected: str
) -> None:
    binary = tmp_path / "财税管家 [甲] & 乙.exe"
    binary.write_bytes(b"P" * 1025)
    payload = tmp_path / "运行环境 [1].zip"
    with ZipFile(payload, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("portable/", "")
        archive.writestr("portable/one", b"a" * 1024)
        archive.writestr("portable/two", b"b" * (payload_bytes - 1024))
    result = _preprocess(
        tmp_path,
        "KXCZ_CUSTOMER_V2",
        "WAILS_INSTALL_SCOPE=user",
        f"ARG_WAILS_AMD64_BINARY={binary}",
        f"ARG_PORTABLE_ZIP={payload}",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    # LogicLib quotes its macro arguments with backticks.
    code = result.stdout.replace("`", '"')
    assert f'StrCpy $0 "{expected}"' in code
    assert "GetSize" not in code and "/S=0K" not in code
    assert "estimated-size.ps1" not in code and str(tmp_path) not in code
    assert "ReadRegDWORD $1 HKCU" in code and "WriteRegDWORD HKCU" in code
    assert 'StrCmp "$UpdateBackup" ""' in code and "IfErrors" in code
    assert r'IfFileExists "$INSTDIR\$UpdateBackup\KXCZ.exe"' in code
    assert r'IfFileExists "$INSTDIR\$UpdateBackup\portable\*"' in code
    assert "IntOp $2 0xFFFFFFFF - $0" in code and "IntCmpU" in code
    assert code.index("ReadRegDWORD") < code.index("IntOp $0 $0 + $1") < code.index("WriteRegDWORD")


@pytest.mark.parametrize(
    "defines, hive",
    [
        (["ARG_WAILS_AMD64_BINARY=stub", "ARG_PORTABLE_ZIP=stub"], "HKLM"),
        (["KXCZ_CUSTOMER_V2", "WAILS_INSTALL_SCOPE=user", "ARG_WAILS_AMD64_BINARY=stub"], "HKCU"),
        (
            [
                "KXCZ_CUSTOMER_V2",
                "WAILS_INSTALL_SCOPE=user",
                "ARG_WAILS_ARM64_BINARY=stub",
                "ARG_PORTABLE_ZIP=stub",
            ],
            "HKCU",
        ),
    ],
)
def test_other_builds_keep_size_fallback(tmp_path: Path, defines: list[str], hive: str) -> None:
    result = _preprocess(tmp_path, *defines)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "/S=0K" in result.stdout and f"WriteRegDWORD {hive}" in result.stdout


def test_corrupt_runtime_rejected_during_size_estimate(tmp_path: Path) -> None:
    invalid = tmp_path / "invalid.zip"
    invalid.write_bytes(b"not an archive")
    result = _preprocess(
        tmp_path,
        "KXCZ_CUSTOMER_V2",
        "WAILS_INSTALL_SCOPE=user",
        f"ARG_WAILS_AMD64_BINARY={invalid}",
        f"ARG_PORTABLE_ZIP={invalid}",
    )
    assert result.returncode != 0
