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
        repaired = self.root / "recovered" / version
        if repaired.is_dir():
            return repaired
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
                raise ContentError(
                    f"automatic content downgrade refused: requested={verified.catalog.version}, "
                    f"highest_verified={highest}"
                )
            files = {f"source/{name}": data for name, data in verified.files.items()}
            files.update({"content.zip": payload, "release.json": envelope})
            try:
                destination = self.release_root(verified.catalog.version)
                if destination.exists():
                    if (destination / "release.json").read_bytes() != envelope:
                        raise ContentError("cached version identity changed")
                    if (destination / "content.zip").read_bytes() != payload:
                        raise ContentError("cached archive identity changed")
                    if validate_source(destination / "source") != verified.catalog:
                        raise ContentError("cached version identity changed")
                else:
                    atomic_new_tree(destination, files)
            except PermissionError:
                # Build from the authenticated input under the current user's ACL.
                # The old tree may deny both reads and renames. Leave it intact.
                recovered = self.root / "recovered" / verified.catalog.version
                atomic_new_tree(recovered, files)
            if highest is None or version_tuple(verified.catalog.version) > version_tuple(highest):
                atomic_json(checkpoint, {"highest_version": verified.catalog.version})
        return verified

    def load(self, version: str) -> VerifiedRelease:
        version_tuple(version)
        destination = self.release_root(version)
        payload = (destination / "content.zip").read_bytes()
        envelope = (destination / "release.json").read_bytes()
        verified = verify_release(
            payload,
            envelope,
            self.trusted_keys,
            app_version=self.app_version,
            capabilities=self.capabilities,
        )
        if verified.catalog.version != version:
            raise ContentError("cached version identity changed")
        try:
            if validate_source(destination / "source") != verified.catalog:
                raise ContentError("cached version identity changed")
        except PermissionError:
            return self.stage(payload, envelope, allow_downgrade=True)
        return verified
