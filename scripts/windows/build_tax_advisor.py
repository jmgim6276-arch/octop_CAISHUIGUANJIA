"""Stage the pinned Windows x64 税参谋 runtime or verify it in a customer ZIP.

Use the signed installation only for unchanged assets and the x86 Qt runtime.
The embedded host, calculators and native x64 workers come from the new revision.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import shutil
import stat
import tempfile
import time
from pathlib import Path
from zipfile import ZipFile

RELEASE = "stable-bridge-1208"
MANIFEST = f"manifests/{RELEASE}.json"
MANIFEST_SHA256 = "f7528cd7fe28fb69cb2afc54f162a01f0dc1f3e2acd73da32526f9965825e5eb"
PREFIX = "KXCZ-windows-amd64/tax-advisor/"
REVISION = "ecef32cac72400e46f24c85cf405b12fd9231444"
REPLACED = {
    "program/caishui-ui-shell.exe",
    "program/pdf-parser.exe",
    "program/excel-parser.exe",
    "program/invoice-processing-pdf-worker.exe",
    "program/invoicebatch-ofd/lib/batik-all-1.19.jar",
    "program/imageformats/qicns.dll",
    "program/imageformats/qtga.dll",
    "program/imageformats/qwbmp.dll",
}
ASSETS = {
    "invoice-turnover-worker.py": "invoice-turnover-worker.py",
    "minimum-wage/regions.json": "minimum-wage/regions.json",
    "social-contribution/regions.json": "assets/social-contribution/regions.json",
    "pension-data/initial.json": "assets/retirement-pension/initial.json",
    "assets/smart-tax/source-hover.json": "assets/smart-tax/source-hover.json",
    "invoicebatch-ofd/NOTICE.txt": "invoicebatch-ofd/NOTICE.txt",
    "invoicebatch-ofd/dependencies.lock.json": "invoicebatch-ofd/dependencies.lock.json",
}
FONT_VIEW = "invoicebatch-ofd/scm-ofd-font-view.jar"
FONT_HASH = "1f62d8fb205263f5a9b72546f99e16dbef713faff7d998ac836505d883acc821"
NATIVE = {
    "Qt5Core.dll",
    "Qt5Gui.dll",
    "libgcc_s_seh-1.dll",
    "libstdc++-6.dll",
    "libwinpthread-1.dll",
    "pdfium.dll",
    "pdf-parser.exe",
    "invoice-processing-pdf-worker.exe",
    "word-export-worker.exe",
}
REQUIRED = {
    *ASSETS,
    FONT_VIEW,
    "excel-parser.exe",
    "runtime/python/python.exe",
    "runtime/python/python311._pth",
    "runtime/python/python311.dll",
    "third-party/native64/runtime64-lock.json",
    "third-party/ppt-requirements.txt",
    "third-party/README.txt",
    "third-party/msvc/NOTICE.txt",
    *("runtime/native64/" + file for file in NATIVE),
}


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _machine(path: Path) -> bytes:
    with path.open("rb") as exe:
        header = exe.read(64)
        if header[:2] == b"MZ":
            exe.seek(int.from_bytes(header[60:64], "little"))
            pe = exe.read(6)
            if pe.startswith(b"PE\0\0"):
                return pe[4:]
    return b""


def seal_overlay(overlay: Path, source: Path) -> None:
    """Finish a clean upstream native runtime build. Never seal an installed user tree."""
    program = overlay / "program"
    for key, name in ASSETS.items():
        target = program / key
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write((source / "app" / name).read_bytes().replace(b"\r\n", b"\n"))
    rows = {}
    for path in program.rglob("*"):
        if path.is_file():
            key = path.relative_to(program).as_posix()
            if key not in REQUIRED and not key.startswith(
                ("runtime/python/", "third-party/native64/", "third-party/msvc/")
            ):
                raise ValueError(f"unexpected overlay asset: {key}")
            if path.resolve(strict=True) != path.absolute() or path.suffix.lower() in {
                ".db",
                ".log",
                ".pyc",
                ".sqlite",
            }:
                raise ValueError(f"invalid overlay asset: {key}")
            rows[key] = [path.stat().st_size, _digest(path)]
    _validate_overlay(overlay, rows)
    with (overlay / "files.json").open("x", encoding="utf-8") as receipt:
        json.dump({"revision": REVISION, "files": rows}, receipt, sort_keys=True)


def _validate_overlay(overlay: Path, rows: dict) -> None:
    if missing := REQUIRED.difference(rows):
        raise ValueError(f"missing tax advisor overlay: {min(missing)}")
    if rows[FONT_VIEW][1] != FONT_HASH:
        raise ValueError("unexpected OFD adapter")
    for name in (*("runtime/native64/" + file for file in NATIVE), "runtime/python/python.exe"):
        if _machine(overlay / "program" / name) != b"\x64\x86":
            raise ValueError(f"expected a Windows x64 executable: {name}")
    if _machine(overlay / "program/excel-parser.exe") not in (b"\x64\x86", b"\x4c\x01"):
        raise ValueError("invalid Excel parser")


def overlay_files(overlay: Path) -> dict[str, tuple[int, str]]:
    receipt = json.loads((overlay / "files.json").read_bytes())
    if receipt["revision"] != REVISION:
        raise ValueError("unexpected tax advisor revision")
    rows = receipt["files"]
    _validate_overlay(overlay, rows)
    result = {}
    for name, (size, sha) in rows.items():
        if (
            "\\" in name
            or ":" in name
            or set(name.split("/")) & {"", ".", ".."}
            or (
                name not in REQUIRED
                and not name.startswith(
                    ("runtime/python/", "third-party/native64/", "third-party/msvc/")
                )
            )
        ):
            raise ValueError(f"unexpected tax advisor path: {name}")
        result["program/" + name] = (size, sha)
    return result


def program_files(manifest: bytes) -> dict[str, tuple[int, str]]:
    # Pin the original signed envelope, including the file list, before parsing it.
    if hashlib.sha256(manifest).hexdigest() != MANIFEST_SHA256:
        raise ValueError("unexpected tax advisor manifest")
    payload = json.loads(base64.b64decode(json.loads(manifest)["payload"], validate=True))
    if (
        payload["release_id"] != RELEASE
        or payload["version"] != "2.0.0.1208"
        or payload["platform"] != "windows-x64"
        or payload["source_commit"] != "8ef6731ec02398dae3fda15bdb3791197ed91491"
    ):
        raise ValueError("unexpected tax advisor release")
    files = {}
    for item in payload["files"]:
        name = item["path"]
        if not name.startswith("program/"):
            continue
        if "\\" in name or ":" in name or set(name.split("/")) & {"", ".", ".."}:
            raise ValueError("invalid tax advisor path")
        files[name] = (item["size"], item["sha256"])
    if "program/caishui-ui-shell.exe" not in files:
        raise ValueError("missing tax advisor application")
    return {
        k: v
        for k, v in files.items()
        if k not in REPLACED and not k.startswith(("program/runtime/", "program/third-party/msvc/"))
    }


def _helpers(cli: Path, analysis: Path, embedded: Path) -> dict[str, bytes]:
    result = {"revision.txt": (REVISION + "\n").encode("ascii")}
    for path, name, checksum in (
        (cli, "tax-advisor-cli.exe", "cli.sha256"),
        (analysis, "tax-analysis.exe", "analysis.sha256"),
        (embedded, "tax-embedded.exe", "embedded.sha256"),
    ):
        if path.name != name or path.is_symlink() or not path.is_file():
            raise ValueError(f"expected a local build of {name}")
        data = path.read_bytes()
        # The x64 customer package contains the upstream 32-bit Qt runtime.
        # A 64-bit helper cannot load its Qt5Core.dll.
        if _machine(path) != b"\x4c\x01":
            raise ValueError(f"expected a Windows x86 executable: {name}")
        version = "2.0.0.1219" if name == "tax-embedded.exe" else REVISION[:8]
        if not any(version.encode(charset) in data for charset in ("ascii", "utf-16le")):
            raise ValueError(f"unexpected tax advisor helper version: {name}")
        result[f"program/{name}"] = data
        result[checksum] = (hashlib.sha256(data).hexdigest() + "\n").encode("ascii")
    return result


def stage(
    source: Path, cli: Path, analysis: Path, embedded: Path, overlay: Path, output: Path
) -> None:
    source = source.resolve(strict=True)
    overlay = overlay.resolve(strict=True)
    if (
        output.exists()
        or output.is_symlink()
        or any(output.resolve().is_relative_to(root) for root in (source, overlay))
    ):
        raise ValueError("use a new tax advisor output directory outside the installation")
    manifest = (source / MANIFEST).read_bytes()
    current = overlay_files(overlay)
    files = program_files(manifest) | current
    additions = {"manifest.json": manifest, **_helpers(cli, analysis, embedded)}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        target = Path(scratch) / "tax-advisor"
        for name, (size, digest) in files.items():
            original = overlay / name if name in current else source / "versions" / RELEASE / name
            if original.resolve(strict=True) != original or original.stat().st_size != size:
                raise ValueError(f"unexpected tax advisor file: {name}")
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with original.open("rb") as src, dest.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            with dest.open("rb") as staged:
                if hashlib.file_digest(staged, "sha256").hexdigest() != digest:
                    raise ValueError(f"changed tax advisor file: {name}")
        for name, data in additions.items():
            with (target / name).open("xb") as dst:
                dst.write(data)
        # Windows antivirus can briefly hold an executable open after copy.
        for attempt in range(31):
            try:
                target.rename(output)
                break
            except PermissionError:
                if output.exists() or attempt == 30:
                    raise
                time.sleep(0.2)


def verify_archive(
    archive: Path,
    cli: Path | None,
    analysis: Path | None,
    embedded: Path | None,
    overlay: Path | None,
    *,
    optional: bool = False,
) -> None:
    with ZipFile(archive) as package:
        members = [
            entry
            for entry in package.infolist()
            if "/tax-advisor/" in "/" + entry.filename.replace("\\", "/").casefold()
        ]
        if not members and optional:
            return
        if cli is None or analysis is None or embedded is None or overlay is None:
            raise ValueError(
                "tax advisor ZIP requires the embedded application, overlay and helpers"
            )
        if PREFIX + "manifest.json" not in package.namelist():
            raise ValueError("missing tax advisor ZIP manifest")
        if package.getinfo(PREFIX + "manifest.json").file_size > 2_000_000:
            raise ValueError("oversized tax advisor ZIP manifest")
        manifest = package.read(PREFIX + "manifest.json")
        files = program_files(manifest) | overlay_files(overlay)
        for name, data in {"manifest.json": manifest, **_helpers(cli, analysis, embedded)}.items():
            files[name] = (len(data), hashlib.sha256(data).hexdigest())
        for member in members:
            path = member.filename
            if member.is_dir() and not stat.S_ISLNK(member.external_attr >> 16):
                continue
            name = path.removeprefix(PREFIX)
            expected = files.pop(name, None)
            if (
                expected is None
                or member.file_size != expected[0]
                or stat.S_ISLNK(member.external_attr >> 16)
            ):
                raise ValueError(f"unexpected tax advisor ZIP entry: {path}")
            with package.open(member) as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != expected[1]:
                    raise ValueError(f"changed tax advisor ZIP entry: {path}")
        if files:
            raise ValueError(f"missing tax advisor ZIP entry: {next(iter(files))}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path)
    action.add_argument("--verify", type=Path)
    action.add_argument("--seal-overlay", type=Path)
    parser.add_argument("--overlay", type=Path)
    parser.add_argument("--embedded", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--cli", type=Path)
    parser.add_argument("--analysis", type=Path)
    parser.add_argument("--allow-absent", action="store_true", help="Verify an untargeted build")
    args = parser.parse_args()
    if args.seal_overlay and args.source:
        seal_overlay(args.seal_overlay.resolve(strict=True), args.source)
    elif args.verify:
        verify_archive(
            args.verify,
            args.cli,
            args.analysis,
            args.embedded,
            args.overlay,
            optional=args.allow_absent,
        )
    elif args.source and args.cli and args.analysis and args.embedded and args.overlay:
        stage(args.source, args.cli, args.analysis, args.embedded, args.overlay, args.output)
    else:
        parser.error("--output requires --source, --cli, --analysis, --embedded and --overlay")
