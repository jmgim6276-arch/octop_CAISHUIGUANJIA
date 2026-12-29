"""Stage or verify the exact offline voice files for a Windows x64 customer ZIP."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from zipfile import ZipFile

LOCK_PATH = Path(__file__).with_name("voice-win-x64.json")


def files() -> dict[str, str]:
    hashes: dict[str, str] = json.loads(LOCK_PATH.read_text(encoding="utf-8"))["sha256"]
    if not hashes or any(
        not name.startswith(("voice/", "packages/sherpa_onnx/"))
        or "\\" in name
        or ":" in name
        or ".." in name.split("/")
        for name in hashes
    ):
        raise ValueError("invalid offline voice lock")
    return hashes


def stage(source: Path, target: Path) -> None:
    source = source.resolve(strict=True)
    target = target.resolve(strict=True)
    for name, digest in files().items():
        item = source / name
        dst = target / name
        if item.resolve(strict=True) != item or dst.resolve() != dst or dst.exists():
            raise ValueError(f"ambiguous offline dictation path: {name}")
        with item.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise ValueError(f"unexpected dictation component: {name}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(item, dst)


def verify_archive(archive: Path) -> None:
    prefix = "KXCZ-windows-amd64/"
    with ZipFile(archive) as bundle:
        expected = {prefix + name: digest for name, digest in files().items()}
        for entry in bundle.infolist():
            if entry.is_dir():
                continue
            name = entry.filename
            key = name.replace("\\", "/").casefold()
            if key.startswith(
                (prefix.lower() + "voice/", prefix.lower() + "packages/sherpa_onnx/")
            ):
                digest = expected.pop(name, None)
                if digest is None or (entry.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError(f"unexpected offline voice file: {name}")
                with bundle.open(entry) as f:
                    if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                        raise ValueError(f"changed offline voice file: {name}")
        if expected:
            raise ValueError(f"missing offline voice file: {next(iter(expected))}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--verify", type=Path)
    action.add_argument("--stage", nargs=2, type=Path, metavar=("SOURCE", "TARGET"))
    args = parser.parse_args()
    if args.verify:
        verify_archive(args.verify)
    else:
        stage(*args.stage)
