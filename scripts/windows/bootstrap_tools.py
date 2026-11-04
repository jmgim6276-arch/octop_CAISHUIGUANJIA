"""Install the pinned Go SDK under this checkout without changing system PATH."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / ".tools"
VERSION = "go1.25.14"
ARCHIVE = f"{VERSION}.windows-amd64.zip"
SHA256 = "119044a92b3987c341cd6aebb256676dd4780d292f7b4e72a3e9976677841697"


def main() -> None:
    executable = TOOLS / "go/bin/go.exe"
    if executable.exists():
        version = subprocess.check_output([str(executable), "version"], text=True).strip()
        if version != f"go version {VERSION} windows/amd64":
            raise RuntimeError(f"Unexpected local Go SDK: {version}")
        print(version)
        return
    TOOLS.mkdir(exist_ok=True)
    archive_path = TOOLS / ARCHIVE
    if not archive_path.exists():
        with (
            urllib.request.urlopen(f"https://go.dev/dl/{ARCHIVE}", timeout=60) as source,
            archive_path.open("wb") as destination,
        ):
            shutil.copyfileobj(source, destination)
    with archive_path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != SHA256:
            raise RuntimeError(f"Go archive checksum mismatch: {archive_path}")
    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(TOOLS)
    print(subprocess.check_output([str(executable), "version"], text=True).strip())
    archive_path.unlink()


if __name__ == "__main__":
    main()
