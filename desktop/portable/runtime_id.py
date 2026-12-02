"""Fingerprint the exact public runtime ZIP used by this installer build."""

import argparse
import hashlib
from pathlib import Path

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    with args.archive.open("rb") as stream:
        print(hashlib.file_digest(stream, "sha256").hexdigest())
