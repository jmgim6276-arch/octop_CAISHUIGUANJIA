"""Read-only package views materialized from the verified, canonical content release.

The active pointer changes only under the application's content-update reservation.
Existing harnesses keep immutable version directories until they are reloaded.
"""

from __future__ import annotations

from pathlib import Path

from octop.infra.db.repos.skill_packages import SkillPackageRow

from .catalog import ContentError, canonical_json, content_path, parse_json, sha256
from .release import VerifiedRelease, version_tuple
from .storage import atomic_json, atomic_new_tree, installed_version_path, store_path


def package_id(identifier: str) -> str:
    return "kxcz_" + sha256(identifier.encode())[:24]


def is_official(identifier: str) -> bool:
    return identifier.startswith("kxcz_")


class OfficialPackages:
    def __init__(self, packages_root: Path, public_versions: Path | None = None) -> None:
        self.root = store_path(packages_root / ".company-content")
        self.public_versions = store_path(public_versions) if public_versions else None

    def version_root(self, version: str) -> Path:
        recovered = self.root / "recovered" / version
        if recovered.is_dir():
            return recovered
        public = self.public_versions / version if self.public_versions is not None else None
        pointer = self.root / "active.json"
        if public is None and pointer.is_file():
            active = parse_json(pointer.read_bytes())
            saved = active.get("public_versions")
            if isinstance(saved, str):
                public = Path(saved) / version
                if active.get("version") == version:
                    public = installed_version_path(public, package=True)
        if public is not None and public.is_dir():
            return public
        return self.root / "versions" / version

    def version(self) -> str | None:
        path = self.root / "active.json"
        if not path.exists():
            return None
        value = parse_json(path.read_bytes())["version"]
        if value is not None:
            version_tuple(value)
        return value if isinstance(value, str) else None

    def prepare(self, release: VerifiedRelease) -> None:
        """Write the disposable projection once; never mutate a running version."""
        files: dict[str, bytes] = {}
        rows = []
        skills = {skill.id: skill for skill in release.catalog.skills}
        for package in release.catalog.packages:
            identifier = package_id(package.id)
            rows.append(
                {
                    "id": identifier,
                    "name": package.name,
                    "description": package.description,
                    "skill_count": len(package.skills),
                }
            )
            for skill_id in package.skills:
                skill = skills[skill_id]
                prefix = f"skills/{skill_id}/"
                for path, data in release.files.items():
                    if path.startswith(prefix):
                        files[f"{identifier}/skills/{skill.runtime_slug}/{path[len(prefix) :]}"] = (
                            data
                        )
        files["packages.json"] = canonical_json(rows)
        version = release.catalog.version
        try:
            self._prepare_tree(self.version_root(version), files)
        except PermissionError:
            atomic_new_tree(self.root / "recovered" / version, files)

    @staticmethod
    def _prepare_tree(destination: Path, files: dict[str, bytes]) -> None:
        if destination.exists():
            # Re-entry after an interrupted activation must not trust a corrupted view.
            def raise_walk_error(error: OSError) -> None:
                raise error

            observed: set[str] = set()
            for directory, dirs, names in destination.walk(on_error=raise_walk_error):
                if any(
                    item.is_symlink() or item.is_junction()
                    for item in (directory, *(directory / d for d in dirs + names))
                ):
                    raise ContentError("official package projection contains a link")
                observed.update(
                    (directory / name).relative_to(destination).as_posix() for name in names
                )
            if observed != files.keys():
                raise ContentError("official package projection inventory changed")
            for relative, data in files.items():
                if (destination / relative).read_bytes() != data:
                    raise ContentError("official package projection changed")
            return
        atomic_new_tree(destination, files)

    def activate(self, version: str | None) -> None:
        if version is not None:
            version_tuple(version)
            if not (self.version_root(version) / "packages.json").is_file():
                raise ContentError("official package version is not prepared")
        pointer: dict[str, object] = {"version": version}
        if self.public_versions is not None:
            pointer["public_versions"] = str(self.public_versions)
        atomic_json(self.root / "active.json", pointer)

    def rows(self) -> list[SkillPackageRow]:
        version = self.version()
        if version is None:
            return []
        rows = parse_json((self.version_root(version) / "packages.json").read_bytes())
        return [
            SkillPackageRow(
                pk=0,
                created_by="company-content",
                icon_name="globe",
                icon_url="",
                copy_policy="snapshot",
                allow_download=True,
                created_at="",
                updated_at="",
                **row,
            )
            for row in rows
        ]

    def skills_dir(self, identifier: str) -> Path:
        content_path(identifier)
        if "/" in identifier:
            raise ContentError("invalid package identifier")
        version = self.version()
        if version is None or not any(row.id == identifier for row in self.rows()):
            raise ContentError("official package is not installed")
        return self.version_root(version) / identifier / "skills"
