"""Stage the pinned Windows x64 税参谋 runtime or verify it in a customer ZIP.

Only the signed release's program/ files and two explicitly built helpers belong
in the portable runtime. Never copy installer state, test material or profiles.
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
    return files


def _helpers(cli: Path, analysis: Path) -> dict[str, bytes]:
    result = {}
    for path, name, checksum in (
        (cli, "tax-advisor-cli.exe", "cli.sha256"),
        (analysis, "tax-analysis.exe", "analysis.sha256"),
    ):
        if path.name != name or path.is_symlink() or not path.is_file():
            raise ValueError(f"expected a local build of {name}")
        data = path.read_bytes()
        # The x64 customer package contains the upstream 32-bit Qt runtime.
        # A 64-bit helper cannot load its Qt5Core.dll.
        pe = int.from_bytes(data[60:64], "little")
        if not data.startswith(b"MZ") or data[pe : pe + 6] != b"PE\0\0\x4c\x01":
            raise ValueError(f"expected a Windows x86 executable: {name}")
        result[f"program/{name}"] = data
        result[checksum] = (hashlib.sha256(data).hexdigest() + "\n").encode("ascii")
    return result


def stage(source: Path, cli: Path, analysis: Path, output: Path) -> None:
    source = source.resolve(strict=True)
    if output.exists() or output.is_symlink() or output.resolve().is_relative_to(source):
        raise ValueError("use a new tax advisor output directory outside the installation")
    manifest = (source / MANIFEST).read_bytes()
    files = program_files(manifest)
    additions = {"manifest.json": manifest, **_helpers(cli, analysis)}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        target = Path(scratch) / "tax-advisor"
        for name, (size, digest) in files.items():
            original = source / "versions" / RELEASE / name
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
    archive: Path, cli: Path | None, analysis: Path | None, *, optional: bool = False
) -> None:
    with ZipFile(archive) as package:
        members = [
            entry
            for entry in package.infolist()
            if "/tax-advisor/" in "/" + entry.filename.replace("\\", "/").casefold()
        ]
        if not members and optional:
            return
        if cli is None or analysis is None:
            raise ValueError(
                "tax advisor ZIP requires both original helper builds for verification"
            )
        if PREFIX + "manifest.json" not in package.namelist():
            raise ValueError("missing tax advisor ZIP manifest")
        if package.getinfo(PREFIX + "manifest.json").file_size > 2_000_000:
            raise ValueError("oversized tax advisor ZIP manifest")
        manifest = package.read(PREFIX + "manifest.json")
        files = program_files(manifest)
        for name, data in {"manifest.json": manifest, **_helpers(cli, analysis)}.items():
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
    parser.add_argument("--source", type=Path)
    parser.add_argument("--cli", type=Path)
    parser.add_argument("--analysis", type=Path)
    parser.add_argument("--allow-absent", action="store_true", help="Verify an untargeted build")
    args = parser.parse_args()
    if args.verify:
        verify_archive(args.verify, args.cli, args.analysis, optional=args.allow_absent)
    elif args.source and args.cli and args.analysis:
        stage(args.source, args.cli, args.analysis, args.output)
    else:
        parser.error("--output requires --source, --cli and --analysis")
