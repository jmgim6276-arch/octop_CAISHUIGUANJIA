"""Exercise the shipped uninstall commands with redirected disposable folders."""

import os
import re
import shutil
import subprocess
import uuid
from contextlib import suppress
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
NSIS = ROOT / "desktop/src/build/windows/nsis"
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows NSIS execution")


def _quote(value: Path | str) -> str:
    return str(value).replace("$", "$$").replace('"', '$\\"')


@pytest.mark.parametrize("personal_files", [False, True], ids=["program-only", "shared-folder"])
def test_uninstall_removes_only_installed_files(tmp_path: Path, personal_files: bool) -> None:
    import winreg

    compiler = shutil.which("makensis") or str(ROOT / ".tools/nsis-3.13/makensis.exe")
    if not Path(compiler).is_file():
        pytest.skip("NSIS is required for the real uninstall regression")
    fixture = tmp_path.resolve()
    install = fixture / "安装目录 with spaces"
    appdata = fixture / "appdata"
    programs = fixture / "programs"
    desktop = fixture / "desktop"
    unique_name = "KXCZ-Uninstall-QA-" + uuid.uuid4().hex
    registry_path = "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\" + unique_name
    preserved = {
        appdata / "KXCZ.exe/user-file.txt": b"existing application data",
        fixture / ".kxcz/customer-client/kxcz.db": b"customer database",
        fixture / "Downloads/.kxcz/expert/business.txt": b"expert business file",
        fixture / "other-app/keep.txt": b"another application",
    }
    if personal_files:
        preserved[install / "customer.xlsx"] = b"personal workbook"
        preserved[install / "reports/tax.txt"] = b"personal report"
    installed = {
        install / "KXCZ.exe": b"fixture application, never executed",
        install / "uninstall.exe": b"fixture uninstaller, never executed",
        programs / f"{unique_name}.lnk": b"fixture shortcut",
        desktop / f"{unique_name}.lnk": b"fixture shortcut",
    }
    for path, data in (preserved | installed).items():
        path.resolve().relative_to(fixture)
        assert not path.exists()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    source = (NSIS / "project.nsi").read_text(encoding="utf-8")
    match = re.search(r'Section "uninstall"\s*\n(.*?)\nSectionEnd', source, re.S)
    assert match is not None
    commands = match[1]
    assert set(re.findall(r"!insertmacro\s+(\S+)", commands)) == {
        "wails.setShellContext",
        "wails.unassociateFiles",
        "wails.unassociateCustomProtocols",
        "wails.deleteUninstaller",
    }
    # Keep actual NSIS filesystem commands and helper macros. Redirect shell
    # folders, registry identity and INSTDIR so nothing touches a real install.
    shell_vars = {
        "appdata": "$qaAppData",
        "smprograms": "$qaPrograms",
        "desktop": "$qaDesktop",
        "temp": "$qaTemp",
    }
    commands = re.sub(
        r"\$(AppData|SMPROGRAMS|DESKTOP|TEMP)\b",
        lambda item: shell_vars[item[1].lower()],
        commands,
        flags=re.I,
    )
    assert not re.search(r"\$(AppData|SMPROGRAMS|DESKTOP|TEMP)\b", commands, re.I)
    for line in commands.splitlines():
        instruction = line.strip().split(maxsplit=1)
        if instruction and not instruction[0].startswith(("#", ";")):
            assert instruction[0] in {"Delete", "RMDir", "SetOutPath", "!insertmacro", "ExecWait"}
            if instruction[0] == "ExecWait":
                assert "--remove-installed-runtime" in line
    executable = fixture / "run-uninstall-commands.exe"
    script = fixture / "uninstall-regression.nsi"
    script.write_text(
        f'''Unicode true
Name "Disposable uninstall regression"
OutFile "{_quote(executable)}"
SilentInstall silent
AutoCloseWindow true
!define WAILS_INSTALL_SCOPE "user"
!define ARG_WAILS_AMD64_BINARY "not-used"
!define INFO_PRODUCTNAME "{unique_name}"
!define UNINST_KEY_NAME "{unique_name}"
!include "{_quote(NSIS / "wails_tools.nsh")}"
Var qaAppData
Var qaPrograms
Var qaDesktop
Var qaTemp
Section
    StrCpy $INSTDIR "{_quote(install)}"
    StrCpy $qaAppData "{_quote(appdata)}"
    StrCpy $qaPrograms "{_quote(programs)}"
    StrCpy $qaDesktop "{_quote(desktop)}"
    StrCpy $qaTemp "{_quote(fixture)}"
    SetOutPath "{_quote(install)}"
{commands}
SectionEnd
''',
        encoding="utf-8",
    )
    compile_result = subprocess.run(
        [compiler, "/V2", "/INPUTCHARSET", "UTF8", str(script)],
        capture_output=True,
        timeout=60,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert compile_result.returncode == 0, compile_result.stdout + compile_result.stderr
    # Never replace an existing registration, even with the random QA name.
    with pytest.raises(FileNotFoundError):
        winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, registry_path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        )
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, registry_path, 0, winreg.KEY_WRITE | winreg.KEY_WOW64_64KEY
        ) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, unique_name)
        result = subprocess.run(
            [str(executable), "/S"],
            cwd=fixture,
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        missing = [
            str(path.relative_to(fixture))
            for path, data in preserved.items()
            if not path.is_file() or path.read_bytes() != data
        ]
        assert not missing, f"Uninstall removed or changed personal files: {missing}"
        assert all(not path.exists() for path in installed)
        assert install.exists() is personal_files
        with pytest.raises(FileNotFoundError):
            winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, registry_path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY
            )
    finally:
        with suppress(FileNotFoundError):
            winreg.DeleteKeyEx(winreg.HKEY_CURRENT_USER, registry_path, winreg.KEY_WOW64_64KEY)
