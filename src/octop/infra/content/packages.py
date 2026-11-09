"""Read-only package views materialized from the verified, canonical content release.

The active pointer changes only under the application's content-update reservation.
Existing harnesses keep immutable version directories until they are reloaded.
"""

from __future__ import annotations

from pathlib import Path

from octop.infra.db.repos.skill_packages import SkillPackageRow

from .catalog import ContentError, canonical_json, content_path, parse_json, sha256
from .release import VerifiedRelease, version_tuple
from .storage import atomic_json, atomic_new_tree, store_path


def package_id(identifier: str) -> str:
    return "kxcz_" + sha256(identifier.encode())[:24]


def is_official(identifier: str) -> bool:
    return identifier.startswith("kxcz_")


class OfficialPackages:
    def __init__(self, packages_root: Path) -> None:
        self.root = store_path(packages_root / ".company-content")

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
        destination = self.root / "versions" / release.catalog.version
        if destination.exists():
            # Re-entry after an interrupted activation must not trust a corrupted view.
            observed = set()
            for item in (destination, *destination.rglob("*")):
                if item.is_symlink() or item.is_junction():
                    raise ContentError("official package projection contains a link")
                if item.is_file():
                    observed.add(item.relative_to(destination).as_posix())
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
            if not (self.root / "versions" / version / "packages.json").is_file():
                raise ContentError("official package version is not prepared")
        atomic_json(self.root / "active.json", {"version": version})

    def rows(self) -> list[SkillPackageRow]:
        version = self.version()
        if version is None:
            return []
        rows = parse_json((self.root / "versions" / version / "packages.json").read_bytes())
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
        return self.root / "versions" / version / identifier / "skills"
