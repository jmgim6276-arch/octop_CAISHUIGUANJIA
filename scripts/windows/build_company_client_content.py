"""Prepare the public content directory placed beside a customer's portable launch.py."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from octop.infra.content.bundle import build_bundle, read_bounded
from octop.infra.content.release import MAX_ARCHIVE_BYTES


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--content", type=Path, required=True, help="Signed release content.zip")
    parser.add_argument("--signature", type=Path, required=True, help="Matching release.json")
    parser.add_argument("--trust", type=Path, required=True, help="Pinned public trust JSON")
    parser.add_argument("--authority", required=True, help="Company HTTPS URL")
    parser.add_argument("--output", type=Path, required=True, help="New company-content directory")
    args = parser.parse_args()
    result = build_bundle(
        args.output,
        payload=read_bounded(args.content, MAX_ARCHIVE_BYTES),
        envelope=read_bounded(args.signature, 65_536),
        trust_file=args.trust,
        authority_url=args.authority,
    )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
