"""Prepare public, signed resources during installation, without any user DB."""

import logging
import shutil
import tempfile
from pathlib import Path

from octop import __version__

from .bundle import read_bounded, read_bundle_header
from .catalog import ContentError, sha256
from .client import ReleaseCache
from .packages import OfficialPackages
from .release import MAX_ARCHIVE_BYTES, verify_descriptor
from .runtime import capabilities, parse_trusted_keys, save_capabilities
from .storage import public_content_root, store_path


def prepare_public_content(runtime: Path, previous: Path | None = None) -> None:
    bundle = runtime / "company-content"
    if not bundle.is_dir():
        return
    bundle = store_path(bundle)
    profile, public = read_bundle_header(bundle)
    keys = parse_trusted_keys(public)
    # Pin the envelope we checked. ReleaseCache.stage authenticates these exact
    # bytes, including the payload, inventory and runtime, before writing files.
    current = read_bounded(bundle / "release.json", 65_536)
    if verify_descriptor(current, keys).release.version != profile["content_version"]:
        raise ContentError("bundled content version mismatch")
    supported = capabilities(
        probe_timeout=120, report_path=runtime / "public-content" / "install-diagnostics.json"
    )
    content = public_content_root(runtime)
    cache = ReleaseCache(
        content / "cache",
        keys,
        app_version=__version__,
        capabilities=supported,
    )
    packages = OfficialPackages(content / "packages")
    prepared: set[tuple[str, str]] = set()

    def prepare(source: Path, envelope: bytes | None = None) -> None:
        # Preparing a public version does not activate or downgrade any user.
        payload = read_bounded(source / "content.zip", MAX_ARCHIVE_BYTES)
        if envelope is None:
            envelope = read_bounded(source / "release.json", 65_536)
        # An update can carry the exact same release as the previous install.
        # Only reuse work completed in this call, never a version label or a
        # previously expanded tree. Different bytes must still be verified.
        identity = (sha256(payload), sha256(envelope))
        if identity in prepared:
            return
        verified = cache.stage(payload, envelope, allow_downgrade=True)
        packages.prepare(verified)
        prepared.add(identity)

    # Existing private overlays can still reference older bundled versions.
    # Rebuild those views from signed archives; never copy unverified source files.
    if previous is not None and previous.resolve() != runtime.resolve():
        recover_previous_bundle = False
        try:
            releases = public_content_root(previous) / "cache" / "releases"
            old_releases = sorted(releases.iterdir())
        except FileNotFoundError:
            old_releases = []
        except PermissionError:
            logging.getLogger(__name__).warning("Previous public release index is inaccessible")
            recover_previous_bundle = True
            old_releases = []
        for release in old_releases:
            try:
                if (release / "content.zip").is_file() and (release / "release.json").is_file():
                    prepare(release)
            except PermissionError:
                # Previous installer directories are kept by NSIS. Never grant
                # access to them or copy an unverified expanded source.
                logging.getLogger(__name__).warning(
                    "Previous public archive is inaccessible: %s", release.name
                )
                recover_previous_bundle = True
        if recover_previous_bundle:
            try:
                prepare(previous / "company-content")
            except (PermissionError, FileNotFoundError):
                logging.getLogger(__name__).warning("Previous signed bundle is unavailable")
    prepare(bundle, current)
    save_capabilities(runtime, supported)


def validate_database_copy(backup: Path | None) -> None:
    """Check candidate migrations without schedules, models or live data writes."""
    from octop.infra.db.migrate import run_migrations
    from octop.infra.db.pool import SqlitePool

    with tempfile.TemporaryDirectory(prefix="kxcz-migration-check-") as temporary:
        path = Path(temporary) / "candidate.db"
        if backup is not None:
            shutil.copyfile(backup, path)
        pool = SqlitePool(path)
        try:
            run_migrations(pool)
        finally:
            pool.close()
