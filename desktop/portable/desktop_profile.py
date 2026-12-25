"""Read the public company profile from the exact ZIP embedded in the desktop build.

The portable builder and customer runtime verify the signed content. This helper
only supplies the matching native-shell address; it never reads a local account.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile

_FILES = {"client.json", "trust.json", "content.zip", "release.json"}
_SAFE_URL = re.compile(r"https?://[A-Za-z0-9.\[\]:-]+(?:/[A-Za-z0-9._~/-]*)?")


def company_authority(archive: Path, platform: str, *, required: bool = False) -> str:
    prefix = f"KXCZ-{platform}/company-content/"
    with ZipFile(archive) as package:
        members = [
            f for f in package.infolist() if f.filename.startswith(prefix) and not f.is_dir()
        ]
        if any(
            "/company-content/" in f.filename and not f.filename.startswith(prefix)
            for f in package.infolist()
        ):
            raise ValueError("company ZIP platform does not match the native build")
        if (
            not members
            and not required
            and not any(f.filename.startswith(prefix) for f in package.infolist())
        ):
            return ""
        names = [f.filename.removeprefix(prefix) for f in members]
        if len(names) != len(_FILES) or set(names) != _FILES:
            raise ValueError("customer ZIP must contain exactly the four public bundle files")
        profile = next(f for f in members if f.filename == prefix + "client.json")
        if profile.file_size > 16_384:
            raise ValueError("customer profile exceeds size limit")
        with package.open(profile) as stream:
            data = stream.read(16_385)
        if len(data) > 16_384:
            raise ValueError("customer profile exceeds size limit")
        value = json.loads(data)
    if (
        not isinstance(value, dict)
        or set(value) != {"format", "company_auth_url", "content_version"}
        or type(value["format"]) is not int
        or value["format"] != 1
        or not isinstance(value["content_version"], str)
        or not value["content_version"]
    ):
        raise ValueError("invalid customer profile")
    url = value["company_auth_url"]
    # The result is passed through Task and Go's linker flags. Limit its syntax
    # before it can enter either command parser (also reject Windows %VAR%).
    if not isinstance(url, str) or _SAFE_URL.fullmatch(url) is None:
        raise ValueError("invalid desktop company URL")
    parsed = urlsplit(url)
    _ = parsed.port
    if not parsed.hostname or (
        parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
    ):
        raise ValueError("company URL requires HTTPS (HTTP only on loopback)")
    return url.rstrip("/")


def check_generation(archive: Path, platform: str, url: str, generation: str) -> None:
    """A reused portable ZIP must be for the same service generation and UI."""
    authority = "https://csgj.uf-tree.com/v2"
    if not generation and url != authority:
        return
    if generation != "v2" or url != authority:
        raise ValueError("clean registration requires the v2 service and profile together")
    prefix = f"KXCZ-{platform}/packages/octop/dashboard/"
    with ZipFile(archive) as package:
        entries = package.infolist()
        html = [item for item in entries if item.filename == prefix + "index.html"]
        if (
            len(html) != 1
            or html[0].file_size > 512 * 1024
            or b'<html lang="zh-CN">' not in package.read(html[0])
            or any(item.filename.startswith(prefix + "assets/en.") for item in entries)
            or not any(item.filename.startswith(prefix + "assets/zh.") for item in entries)
        ):
            raise ValueError("clean registration requires a Chinese-only dashboard")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--platform", required=True)
    parser.add_argument("--require-company", action="store_true")
    parser.add_argument("--generation", choices=["", "v2"])
    args = parser.parse_args()
    url = company_authority(args.archive, args.platform, required=args.require_company)
    if args.generation is not None:
        check_generation(args.archive, args.platform, url, args.generation)
    print(url)


if __name__ == "__main__":
    main()
