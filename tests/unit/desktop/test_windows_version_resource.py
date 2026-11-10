"""Read real generated Windows file properties, not only the stamping JSON."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_BUILD = _ROOT / "desktop" / "src" / "build"
_SPEC = importlib.util.spec_from_file_location(
    "desktop_resource_stamp", _BUILD / "stamp_version.py"
)
assert _SPEC is not None and _SPEC.loader is not None
_STAMP = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_STAMP)

pytestmark = pytest.mark.skipif(os.name != "nt", reason="reads actual Windows VERSIONINFO")


def _tool(name: str, relative: str | None = None) -> str:
    found = shutil.which(name)
    if found:
        return found
    if relative is not None:
        bundled = _ROOT / relative
        if bundled.is_file():
            return str(bundled)
    pytest.skip(f"{name} unavailable for native resource integration")


@pytest.mark.parametrize("version", ["1.2.3", "1.0.2b1", "dev"])
def test_windows_reads_stamped_brand_and_version(tmp_path: Path, version: str) -> None:
    go = _tool("go", ".tools/go/bin/go.exe")
    wails = _tool("wails3", ".tools/wails/bin/wails3.exe")
    powershell = _tool("powershell.exe")
    info = tmp_path / "info.json"
    manifest = tmp_path / "app.manifest"
    _STAMP.stamp_info_json(_BUILD / "windows" / "info.json", info, version)
    _STAMP.stamp_manifest(_BUILD / "windows" / "wails.exe.manifest", manifest, version)
    icon = tmp_path / "icon.ico"
    env = dict(os.environ, GOOS="windows", GOARCH="amd64", CGO_ENABLED="0", GO111MODULE="off")

    def run(args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            args,
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=90,
        )

    result = run(
        [
            wails,
            "generate",
            "icons",
            "-input",
            str(_BUILD / "appicon.png"),
            "-windowsfilename",
            str(icon),
            "-macfilename",
            "",
        ]
    )
    assert result.returncode == 0, result.stdout + result.stderr
    result = run(
        [
            wails,
            "generate",
            "syso",
            "-arch",
            "amd64",
            "-icon",
            str(icon),
            "-manifest",
            str(manifest),
            "-info",
            str(info),
            "-out",
            str(tmp_path / "app_windows_amd64.syso"),
        ]
    )
    assert result.returncode == 0, result.stdout + result.stderr
    (tmp_path / "main.go").write_text("package main\nfunc main() {}\n", encoding="utf-8")
    executable = tmp_path / "probe.exe"
    result = run([go, "build", "-buildvcs=false", "-o", str(executable), "."])
    assert result.returncode == 0, result.stdout + result.stderr
    quoted = str(executable).replace("'", "''")
    result = run(
        [
            powershell,
            "-NoProfile",
            "-Command",
            "[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false); "
            f"$resourceVersion=(Get-Item -LiteralPath '{quoted}').VersionInfo; "
            "[pscustomobject]@{company=$resourceVersion.CompanyName;product=$resourceVersion.ProductName;"
            "file=$resourceVersion.FileVersion;version=$resourceVersion.ProductVersion;"
            "major=$resourceVersion.FileMajorPart;minor=$resourceVersion.FileMinorPart;"
            "build=$resourceVersion.FileBuildPart;private=$resourceVersion.FilePrivatePart}"
            "|ConvertTo-Json -Compress",
        ]
    )
    assert result.returncode == 0, result.stdout + result.stderr
    actual = json.loads(result.stdout)
    expected = json.loads(info.read_text(encoding="utf-8"))
    strings = expected["info"]["0000"]
    assert actual["company"] == strings["CompanyName"]
    assert actual["product"] == strings["ProductName"]
    assert actual["file"] == strings["ProductVersion"]
    assert actual["version"] == strings["ProductVersion"]
    numeric_version = _STAMP.four_part_version(expected["fixed"]["file_version"])
    assert numeric_version is not None
    assert [actual[key] for key in ("major", "minor", "build", "private")] == [
        int(part) for part in numeric_version.split(".")
    ]
