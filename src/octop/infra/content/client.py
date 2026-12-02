"""Local verified release cache, separate from mutable expert workspaces."""

from __future__ import annotations

from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .catalog import ContentError, parse_json, validate_source
from .release import VerifiedRelease, verify_release, version_tuple
from .storage import atomic_json, atomic_new_tree, content_lock, store_path


class ReleaseCache:
    def __init__(
        self,
        root: Path,
        trusted_keys: dict[str, Ed25519PublicKey],
        *,
        app_version: str,
        capabilities: set[str],
        public_root: Path | None = None,
    ) -> None:
        self.root = store_path(root)
        self.trusted_keys = trusted_keys
        self.app_version = app_version
        self.capabilities = capabilities
        self.public_root = store_path(public_root) if public_root else None

    def release_root(self, version: str) -> Path:
        if self.public_root is not None:
            public = self.public_root / "releases" / version
            if public.is_dir():
                return public
        return self.root / "releases" / version

    def stage(
        self, payload: bytes, envelope: bytes, *, allow_downgrade: bool = False
    ) -> VerifiedRelease:
        verified = verify_release(
            payload,
            envelope,
            self.trusted_keys,
            app_version=self.app_version,
            capabilities=self.capabilities,
        )
        with content_lock(self.root):
            checkpoint = self.root / "checkpoint.json"
            previous = (
                parse_json(checkpoint.read_bytes())
                if checkpoint.exists()
                else {"highest_version": None}
            )
            highest = previous["highest_version"]
            if (
                highest
                and version_tuple(verified.catalog.version) < version_tuple(highest)
                and not allow_downgrade
            ):
                raise ContentError("automatic content downgrade refused")
            destination = self.release_root(verified.catalog.version)
            if destination.exists():
                current = validate_source(destination / "source")
                if (
                    current != verified.catalog
                    or (destination / "release.json").read_bytes() != envelope
                ):
                    raise ContentError("cached version identity changed")
            else:
                files = {f"source/{name}": data for name, data in verified.files.items()}
                files.update({"content.zip": payload, "release.json": envelope})
                atomic_new_tree(destination, files)
            if highest is None or version_tuple(verified.catalog.version) > version_tuple(highest):
                atomic_json(checkpoint, {"highest_version": verified.catalog.version})
        return verified

    def load(self, version: str) -> VerifiedRelease:
        version_tuple(version)
        destination = self.release_root(version)
        return verify_release(
            (destination / "content.zip").read_bytes(),
            (destination / "release.json").read_bytes(),
            self.trusted_keys,
            app_version=self.app_version,
            capabilities=self.capabilities,
        )
