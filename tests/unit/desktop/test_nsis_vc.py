"""Exercise the offline VC prerequisite without launching a redistributable."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
NSIS = ROOT / "desktop/src/build/windows/nsis"
CHECK = NSIS / "vc-runtime.ps1"


def test_preflight_runs_before_modifying_old_installation() -> None:
    source = (NSIS / "project.nsi").read_text(encoding="utf-8")
    assert source.index("Call RestoreProgram") < source.index("normal_install:")
    assert source.index("normal_install:") < source.index("!ifdef ARG_VC_REDIST_X64")
    assert source.index("-Mode Verify") < source.index('File "/oname=vc_redist.x64.exe"')
    assert source.index("vc_ready:") < source.index("Call BackupProgram")
    assert "SetErrorLevel 3010" in source
    assert "SetErrorLevel 1" in source.split("vc_failed:")[1].split("vc_ready:")[0]
    assert "https://" not in CHECK.read_text(encoding="utf-8")


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
@pytest.mark.parametrize(
    ("scenario", "code", "started"),
    [
        ("ready", 0, False),
        ("newer", 0, False),
        ("missing", 0, True),
        ("outdated", 0, True),
        ("reboot", 3010, True),
        ("invalid-signature", 1, False),
        ("invalid-hash", 1, False),
        ("still-missing", 1, True),
        ("check-only", 1, False),
    ],
)
def test_vc_runtime_decisions(tmp_path: Path, scenario: str, code: int, started: bool) -> None:
    # Stub all machine reads and process execution. No real package is passed.
    powershell = shutil.which("powershell.exe")
    if not powershell:
        pytest.skip("Windows PowerShell required")
    script = tmp_path / "test.ps1"
    script.write_text(
        r"""
param($Script, $Scenario)
$global:ready = $false
function Test-Path {
    param ($LiteralPath, $PathType)
    return ($global:ready -or $Scenario -in 'ready','newer','outdated' -or $LiteralPath -notlike '*vcruntime140_1.dll')
}
function Get-Item {
    param ($LiteralPath)
    $minor = 52
    if ($Scenario -eq 'newer') { $minor = 55 }
    if ($Scenario -eq 'outdated' -and -not $global:ready) { $minor = 39 }
    return @{ VersionInfo = @{ FileMajorPart=14; FileMinorPart=$minor; FileBuildPart=37029; FilePrivatePart=0 } }
}
function Get-FileHash {
    if ($Scenario -eq 'invalid-hash') {return @{Hash='bad'}}
    return @{Hash='9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9'}
}
function Get-AuthenticodeSignature {
    $status = 'Valid'
    if ($Scenario -eq 'invalid-signature') { $status = 'NotSigned' }
    return @{Status=$status; SignerCertificate=@{Subject='CN=Microsoft Corporation, O=Microsoft Corporation'}}
}
function Start-Process {
    [IO.File]::WriteAllText("$PSScriptRoot\called", 'yes')
    if ($Scenario -eq 'reboot') { return @{ExitCode=3010} }
    if ($Scenario -ne 'still-missing') { $global:ready = $true }
    return @{ExitCode=0}
}
$mode = if ($Scenario -eq 'check-only') {'Check'} else {'Ensure'}
& $Script -Mode $mode -PackagePath "$PSScriptRoot\not-a-real-package.exe"
exit $LASTEXITCODE
""",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            str(CHECK),
            scenario,
        ],
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == code, proc.stderr
    assert (tmp_path / "called").exists() == started
