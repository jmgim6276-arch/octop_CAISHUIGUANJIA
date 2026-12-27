"""Identify a packaged runtime and its longest Windows filename compatibility probe."""

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from zipfile import ZipFile

# Mirror the release verifier. The existing build verifies the company signature;
# this helper only binds its filename hint to the same archived content bytes.
_MAX_ARCHIVE_BYTES = 536 * 1024 * 1024
_MAX_FILES = 20_001


def content_probe(archive: Path) -> str:
    """Emit ASCII widths only, never actual filenames, for Go linker arguments."""
    with ZipFile(archive) as outer:
        bundles = [
            f
            for f in outer.infolist()
            if f.filename.partition("/")[2] == "company-content/content.zip"
        ]
        if not bundles:
            return ""
        if len(bundles) != 1:
            raise ValueError("ambiguous company content")
        bundle = bundles[0]
        manifest = outer.getinfo(bundle.filename.removesuffix("content.zip") + "release.json")
        if manifest.file_size > 8 * 1024 * 1024 or bundle.file_size > _MAX_ARCHIVE_BYTES:
            raise ValueError("oversized company release")
        release = json.loads(outer.read(manifest))["release"]
        if release["size"] != bundle.file_size:
            raise ValueError("company archive size changed")
        digest = hashlib.sha256()
        with tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024) as payload:
            with outer.open(bundle) as stream:
                while chunk := stream.read(1024 * 1024):
                    digest.update(chunk)
                    payload.write(chunk)
            if digest.hexdigest() != release["sha256"]:
                raise ValueError("company archive digest changed")
            with ZipFile(payload) as inner:
                if len(inner.infolist()) > _MAX_FILES:
                    raise ValueError("too many company files")
                longest = ""
                limit = 64
                for entry in inner.infolist():
                    for part in entry.filename.split("/"):
                        size = len(part.encode("utf-8"))
                        if size <= limit:
                            continue
                        units = len(part.encode("utf-16-le"))
                        if units > 510:
                            raise ValueError("company filename exceeds Windows limit")
                        if size > units:
                            longest, limit = part, size
                return "".join(str(len(ch.encode("utf-8"))) for ch in longest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--content-probe", action="store_true")
    args = parser.parse_args()
    if args.content_probe:
        print(content_probe(args.archive))
    else:
        with args.archive.open("rb") as stream:
            print(hashlib.file_digest(stream, "sha256").hexdigest())
