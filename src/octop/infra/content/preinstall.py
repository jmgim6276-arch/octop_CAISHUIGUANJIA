"""Prepare public, signed resources during installation, without any user DB."""

import shutil
import tempfile
from pathlib import Path

from octop import __version__

from .bundle import inspect_bundle, read_bounded
from .client import ReleaseCache
from .packages import OfficialPackages
from .release import MAX_ARCHIVE_BYTES
from .runtime import capabilities, save_capabilities, trusted_keys


def prepare_public_content(runtime: Path, previous: Path | None = None) -> None:
    bundle = runtime / "company-content"
    if not bundle.is_dir():
        return
    inspect_bundle(bundle)
    supported = capabilities(probe_timeout=120)
    cache = ReleaseCache(
        runtime / "public-content" / "cache",
        trusted_keys(bundle / "trust.json"),
        app_version=__version__,
        capabilities=supported,
    )
    packages = OfficialPackages(runtime / "public-content" / "packages")

    def prepare(source: Path) -> None:
        # Preparing a public version does not activate or downgrade any user.
        verified = cache.stage(
            read_bounded(source / "content.zip", MAX_ARCHIVE_BYTES),
            read_bounded(source / "release.json", 65_536),
            allow_downgrade=True,
        )
        packages.prepare(verified)

    # Existing private overlays can still reference older bundled versions.
    # Rebuild those views from signed archives; never copy unverified source files.
    if previous is not None and previous.resolve() != runtime.resolve():
        releases = previous / "public-content" / "cache" / "releases"
        if releases.is_dir():
            for release in sorted(releases.iterdir()):
                if (release / "content.zip").is_file() and (release / "release.json").is_file():
                    prepare(release)
    prepare(bundle)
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
