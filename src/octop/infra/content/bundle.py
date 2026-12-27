"""Customer media contains signed public content, never an authority database or key."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from octop import __version__
from octop.config import OctopConfig

from .catalog import ContentError, canonical_json, parse_json
from .release import MAX_ARCHIVE_BYTES, verify_bundle_catalog
from .runtime import parse_trusted_keys, trusted_keys
from .storage import atomic_bytes, atomic_json, atomic_new_tree, content_lock, store_path

BUNDLE_FILES = {"client.json", "trust.json", "content.zip", "release.json"}
TRUST_FILE = "company-content-trust.json"


def read_bounded(path: Path, limit: int) -> bytes:
    if path.is_symlink() or path.is_junction() or path.stat().st_size > limit:
        raise ContentError("invalid bundled content file")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ContentError("bundled content file exceeds limit")
    return data


def build_bundle(
    destination: Path, *, payload: bytes, envelope: bytes, trust_file: Path, authority_url: str
) -> dict[str, Any]:
    """Assemble immutable installer inputs; actual runtime dependencies are checked on login."""
    config = OctopConfig(company_auth_mode="client", company_auth_url=authority_url)
    keys = trusted_keys(trust_file)
    catalog = verify_bundle_catalog(payload, envelope, keys, app_version=__version__)
    required = {c for expert in catalog.experts for c in expert.required_capabilities}
    profile = {
        "format": 1,
        "company_auth_url": config.company_auth_url.rstrip("/"),
        "content_version": catalog.version,
    }
    public = canonical_json(
        {
            "format": 1,
            "keys": {
                identifier: base64.b64encode(key.public_bytes_raw()).decode()
                for identifier, key in keys.items()
            },
        }
    )
    if destination.exists():
        raise ContentError("customer bundle output must be a new directory")
    atomic_new_tree(
        store_path(destination),
        {
            "client.json": canonical_json(profile),
            "trust.json": public,
            "content.zip": payload,
            "release.json": envelope,
        },
    )
    return {**profile, "required_capabilities": sorted(required)}


def read_bundle_header(bundle: Path) -> tuple[dict[str, Any], bytes]:
    """Check media layout and profile. The archive still requires signature verification."""
    bundle = store_path(bundle)
    if {path.name for path in bundle.iterdir()} != BUNDLE_FILES:
        raise ContentError("invalid customer bundle file inventory")
    profile = parse_json(read_bounded(bundle / "client.json", 16_384))
    if (
        not isinstance(profile, dict)
        or set(profile) != {"format", "company_auth_url", "content_version"}
        or profile["format"] != 1
    ):
        raise ContentError("invalid customer bundle profile")
    OctopConfig(company_auth_mode="client", company_auth_url=profile["company_auth_url"])
    public = read_bounded(bundle / "trust.json", 16_384)
    return profile, public


def inspect_bundle(bundle: Path) -> tuple[dict[str, Any], bytes]:
    """Validate installer inputs without creating a customer database or profile."""
    bundle = store_path(bundle)
    profile, public = read_bundle_header(bundle)
    keys = parse_trusted_keys(public)
    payload = read_bounded(bundle / "content.zip", MAX_ARCHIVE_BYTES)
    envelope = read_bounded(bundle / "release.json", 65_536)
    catalog = verify_bundle_catalog(payload, envelope, keys, app_version=__version__)
    if catalog.version != profile["content_version"]:
        raise ContentError("bundled content version mismatch")
    return profile, public


def _fresh_client_home(home: Path, bundle: Path) -> bool:
    """A native shell extracts its runtime before starting the fresh backend."""
    desktop = bundle == home / "portable" / "company-content"
    for item in home.iterdir():
        if item.name in {".write.lock", TRUST_FILE}:
            continue
        # A machine-level installer can now prepare the verified public bundle
        # outside the profile. Only ordinary shell metadata is safe to retain.
        if (
            item.name in {"desktop-settings.json", "desktop-port"}
            and item.is_file()
            and not item.is_symlink()
            and not item.is_junction()
        ):
            continue
        if desktop and not item.is_symlink() and not item.is_junction():
            if item.name == "portable" and item.is_dir():
                continue
            if item.name in {"desktop-settings.json", "desktop-port"} and item.is_file():
                continue
        return False
    return True


def prepare_client_profile(bundle: Path, home: Path) -> None:
    """Initialize a fresh customer home, or relocate the same pinned distribution."""
    bundle = store_path(bundle)
    profile, public = inspect_bundle(bundle)
    keys = parse_trusted_keys(public)
    config = OctopConfig(company_auth_mode="client", company_auth_url=profile["company_auth_url"])
    home = store_path(home)
    with content_lock(home):
        path = home / "config.json"
        previous = parse_json(path.read_bytes()) if path.exists() else {}
        if not path.exists() and not _fresh_client_home(home, bundle):
            raise ContentError("customer bundle requires a fresh or configured customer home")
        if path.exists() and (
            not isinstance(previous, dict)
            or previous.get("company_auth_mode") != "client"
            or previous.get("company_auth_url", "").rstrip("/") != config.company_auth_url
        ):
            raise ContentError("customer bundle requires its own home; existing configuration kept")
        trust = home / TRUST_FILE
        configured_trust = previous.get("company_content_trust_file")
        existing_path = Path(configured_trust) if configured_trust else trust
        if not existing_path.is_absolute():
            existing_path = home / existing_path
        if configured_trust or existing_path.exists():
            existing = trusted_keys(existing_path)
            if set(existing) != set(keys):
                raise ContentError("customer trust identity changed; existing configuration kept")
        # Relocation, missing pins and changed paths still require atomic replacement.
        if not trust.is_file() or trust.is_symlink() or trust.read_bytes() != public:
            atomic_bytes(trust, public)
        updated = {
            **previous,
            "company_auth_mode": "client",
            "company_auth_url": config.company_auth_url,
            "company_content_trust_file": TRUST_FILE,
            "company_content_bundle_dir": str(bundle),
        }
        if updated != previous or path.is_symlink():
            atomic_json(path, updated)
