"""Per-user preflight. Only inert fixtures are packaged and all launches are stubbed."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
NSIS = ROOT / "desktop/src/build/windows/nsis"
CUSTOMER = NSIS / "customer-prerequisites.nsh"
CHECK = NSIS / "vc-runtime.ps1"
WINDOWS = pytest.mark.skipif(os.name != "nt", reason="Windows prerequisite stubs")


def test_components_before_backup_and_without_privilege_override() -> None:
    project = (NSIS / "project.nsi").read_text(encoding="utf8")
    pos = project.index("!insertmacro KxczCustomerPrerequisites")
    assert project.index("Call RestoreProgram") < pos < project.index("Call BackupProgram")
    assert '!if "${REQUEST_EXECUTION_LEVEL}" != "user"' in project
    source = CUSTOMER.read_text(encoding="utf8")
    assert "-ExecutionPolicy" not in source and "RunAs" not in CHECK.read_text(encoding="utf8")
    assert source.index("customer_vc_yes:") < source.index('File "/oname=vc_redist.x64.exe"')
    assert source.index("customer_web_yes:") < source.index('File "MicrosoftEdgeWebview2Setup.exe"')
    assert sum(line.strip().startswith("File ") for line in source.splitlines()) == 3
    assert "SetErrorLevel 3010" in source
    assert "14.52.37029.0" in source and "14.52.37029.0" in CHECK.read_text(encoding="utf8")


def _fixture(folder: Path) -> Path:
    compiler = shutil.which("makensis") or str(ROOT / ".tools/nsis-3.13/makensis.exe")
    if not Path(compiler).is_file():
        pytest.skip("NSIS required")
    for name in ("vc-runtime.ps1", "MicrosoftEdgeWebview2Setup.exe", "vc_redist.x64.exe"):
        (folder / name).write_bytes(b"inert")
    code = []
    for line in CUSTOMER.read_text(encoding="utf8").splitlines():
        text = line.strip()
        if text.startswith("GetDLLVersion "):
            line = 'ReadEnvStr $R0 "VC_HIGH"\nReadEnvStr $R1 "VC_LOW"'
        elif text.startswith("ReadRegStr "):
            hive = text.split()[2]
            line = f'ReadEnvStr $0 "QA_{hive}"'
        elif text.startswith("IfSilent "):
            line = f'ReadEnvStr $7 "QA_SILENT"\nStrCmp $7 1 {text.split()[1]}'
        elif text.startswith("MessageBox "):
            line = f'ReadEnvStr $7 "QA_ALLOW"\nStrCmp $7 1 {text.split()[-1]}'
        elif text.startswith("ExecWait "):
            if "CustomerVC" in text:
                line = 'FileWrite $9 "vc "\nReadEnvStr $0 "VC_STATUS"'
            else:
                assert "CustomerWebView" in text
                line = (
                    'FileWrite $9 "web "\nReadEnvStr $0 "WEB_STATUS"\n'
                    'ReadEnvStr $6 "POST_WEB"\n'
                    "System::Call 'kernel32::SetEnvironmentVariableW(w \"QA_HKCU\",w r6)'"
                )
        elif text.startswith("File "):
            line += '\nFileWrite $9 "unpack "'
        code.append(line)
    fixture = "\n".join(code)
    assert all(x not in fixture for x in ("ExecWait", "ExecShell", "MessageBox", "WriteReg"))
    header = r"""Unicode true
Name "Component test"
OutFile "fixture.exe"
RequestExecutionLevel user
SilentInstall silent
!define ARG_VC_REDIST_X64 "vc_redist.x64.exe"
"""
    footer = r"""
Section
    FileOpen $9 "$EXEDIR\trace" w
    !insertmacro KxczCustomerPrerequisites
    FileWrite $9 "ready"
    FileClose $9
    SetErrorLevel 0
SectionEnd
"""
    (folder / "qa.nsi").write_text(header + fixture + footer, encoding="utf8")
    subprocess.run(
        [compiler, "/V2", "/INPUTCHARSET", "UTF8", "qa.nsi"],
        cwd=folder,
        check=True,
        timeout=40,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return folder / "fixture.exe"


@WINDOWS
def test_customer_preflight_stubs(tmp_path: Path) -> None:
    exe = _fixture(tmp_path)
    defaults = {
        "VC_HIGH": "917556",
        "VC_LOW": "2426732544",
        "QA_HKLM": "152.0.1.12",
        "QA_HKCU": "0.0.0.0",
        "QA_SILENT": "0",
        "QA_ALLOW": "1",
        "VC_STATUS": "0",
        "WEB_STATUS": "0",
        "POST_WEB": "150.1.2.3",
    }
    assert int(defaults["VC_LOW"]) == 37029 << 16
    old = {"VC_LOW": str((37029 << 16) - 1)}
    absent = {"QA_HKLM": "0.0.0.0"}
    cases = [
        ({}, 0, "ready"),
        ({"VC_HIGH": "917557", "VC_LOW": "0"}, 0, "ready"),
        (dict(**absent, QA_HKCU="149.0.0.1"), 0, "ready"),
        (dict(**old, QA_SILENT="1"), 1603, ""),
        (dict(**old, QA_ALLOW="0"), 1603, ""),
        (dict(**old, VC_STATUS="3010"), 3010, "unpack unpack vc "),
        (dict(**old, VC_STATUS="1223"), 1602, "unpack unpack vc "),
        (dict(**old, VC_STATUS="1"), 1603, "unpack unpack vc "),
        (old, 0, "unpack unpack vc ready"),
        (dict(**absent, QA_SILENT="1"), 1603, ""),
        (dict(**absent, QA_ALLOW="0"), 1603, ""),
        (dict(**absent, WEB_STATUS="1"), 1603, "unpack unpack web "),
        (dict(**absent, POST_WEB="0.0.0.0"), 1603, "unpack unpack web "),
        ({"QA_HKLM": "not-installed"}, 0, "unpack unpack web ready"),
        (absent, 0, "unpack unpack web ready"),
        ({**old, **absent}, 0, "unpack unpack vc unpack web ready"),
    ]
    for settings, expected, trace in cases:
        run = subprocess.run(
            [str(exe), "/S"],
            env={**os.environ, **defaults, **settings},
            cwd=tmp_path,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        assert run.returncode == expected, settings
        assert (tmp_path / "trace").read_text() == trace, settings


@WINDOWS
def test_consent_only_microsoft_packages(tmp_path: Path) -> None:
    # Exercise the inert script fixture only in a host permitted to run local
    # scripts. Never change the machine, user or process execution policy.
    shell = shutil.which("pwsh.exe") or shutil.which("powershell.exe")
    if not shell:
        pytest.skip("Windows PowerShell required")
    probe = tmp_path / "vc-runtime.ps1"
    shutil.copyfile(CHECK, probe)
    web = tmp_path / "webview2bootstrapper"
    web.mkdir()
    for path in (tmp_path / "vc_redist.x64.exe", web / "MicrosoftEdgeWebview2Setup.exe"):
        path.write_bytes(b"not executable")
    runner = tmp_path / "simulate.ps1"
    runner.write_text(
        r"""
$ErrorActionPreference='Stop'
function Test-Path { param($LiteralPath,$PathType) return $global:ready }
function Get-Item {
    param($LiteralPath)
    if ($LiteralPath -like 'HK*') {
        $row = [pscustomobject]@{}
        Add-Member -InputObject $row -MemberType ScriptMethod -Name GetValue -Value { '151.0.1.2' }
        return $row
    }
    return @{VersionInfo=@{FileMajorPart=14;FileMinorPart=52;FileBuildPart=37029;FilePrivatePart=0}}
}
function Get-FileHash {
    param($LiteralPath,$Algorithm)
    if ($global:test -eq 'bad-hash') { return @{Hash='bad'} }
    if ($LiteralPath -like '*\MicrosoftEdgeWebview2Setup.exe') {
        return @{Hash='7EBC4CE80143EF89CEA86A61EA151502868DB6CAAA678B8B43660A66ACE11C3A'}
    }
    return @{Hash='9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9'}
}
function Get-AuthenticodeSignature {
    $subject = if ($global:test -eq 'other-signer') {'CN=Other, O=Other'} else {'CN=Microsoft Corporation, O=Microsoft Corporation'}
    $status = if ($global:test -eq 'unsigned') {'NotSigned'} else {'Valid'}
    return @{Status=$status; SignerCertificate=@{Subject=$subject}}
}
function Start-Process {
    param($FilePath,$ArgumentList,$WindowStyle,[switch]$Wait,[switch]$PassThru,$WorkingDirectory)
    $expected = if ($global:modeName -eq 'CustomerVC') {'vc_redist.x64.exe'} else {'webview2bootstrapper\MicrosoftEdgeWebview2Setup.exe'}
    if ($FilePath -ne (Join-Path $PSScriptRoot $expected)) { throw 'wrong executable' }
    if (-not $Wait -or -not $PassThru -or $WindowStyle -ne 'Hidden') { throw 'bad launch' }
    try {
        $stream=[IO.File]::Open($FilePath,'Open','Write','ReadWrite')
        $stream.Dispose()
        throw 'file replaceable'
    } catch [System.IO.IOException] { }
    $global:called=$true
    $global:ready=($global:test -ne 'still-missing')
    $code = switch ($global:test) {
        'cancel' { 1223 }
        'restart' { 3010 }
        'failed' { 10 }
        default { 0 }
    }
    return @{ExitCode=$code}
}
foreach ($modeName in 'CustomerVC','CustomerWebView') {
    foreach ($test in 'ready','missing','bad-hash','unsigned','other-signer','still-missing','failed','cancel','restart') {
        $global:ready=($test -eq 'ready')
        $global:called=$false
        & "$PSScriptRoot\vc-runtime.ps1" -Mode $modeName -PackagePath 'wrong.exe'
        $code=$LASTEXITCODE
        $shouldStart=($test -notin 'ready','bad-hash','unsigned','other-signer')
        $expectedCode = switch ($test) {
            'cancel' {1223}
            'restart' {3010}
            'ready' {0}
            'missing' {0}
            default {1}
        }
        if ($global:called -ne $shouldStart -or $code -ne $expectedCode) {
            throw "$modeName $test observed call=$called exit=$code"
        }
        Write-Output "$modeName $test OK"
    }
}
""",
        encoding="utf8",
    )
    result = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-File", str(runner)],
        cwd=tmp_path,
        capture_output=True,
        timeout=60,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if b"SecurityError" in result.stderr and b"UnauthorizedAccess" in result.stderr:
        pytest.skip("Local policy blocks unsigned PowerShell test fixtures")
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stdout.count(b" OK") == 18
