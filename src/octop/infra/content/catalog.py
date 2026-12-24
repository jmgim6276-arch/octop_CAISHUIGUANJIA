"""Validate the single source used for first-install and subsequent content releases."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from octop.infra.utils.frontmatter import parse_frontmatter

CONTENT_FORMAT: Literal[1] = 1
OPPORTUNITY_PUBLIC = "opportunity-public-v1"
MAX_CONTENT_FILES = 20_000
MAX_CONTENT_BYTES = 512 * 1024 * 1024
Identifier = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,79}$")]
Version = Annotated[str, Field(pattern=r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
_DEVICES = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", re.I)
_PRIVATE_PARTS = frozenset(
    {
        ".git",
        ".dev-data",
        ".dev-home",
        ".dev-state",
        "__pycache__",
        "node_modules",
        "sessions",
        "uploads",
        "outputs",
        "logs",
        "credentials.json",
        "users",
        "customers",
        ".bootstrapped",
    }
)


class ContentError(ValueError):
    """Content is malformed, inconsistent, unsafe, or incompatible."""


def content_path(value: str) -> str:
    """Accept portable relative paths, rejecting Windows aliases and traversal."""
    if not value or "\\" in value or value.startswith("/") or any(ord(c) < 32 for c in value):
        raise ContentError(f"invalid content path: {value!r}")
    parts = value.split("/")
    for part in parts:
        if (
            part in {"", ".", ".."}
            or part != part.strip()
            or part.endswith(".")
            or any(c in part for c in ':*?"<>|')
            or _DEVICES.match(part)
        ):
            raise ContentError(f"non-portable content path: {value!r}")
    return value


def distributable_path(value: str) -> str:
    path = content_path(value)
    for part in PurePosixPath(path).parts:
        low = part.casefold()
        if (
            low in _PRIVATE_PARTS
            or low == ".env"
            or (low.startswith(".env.") and low != ".env.example")
            or low.endswith((".pyc", ".pyo", ".key", ".pem", ".db-wal", ".db-shm"))
        ):
            raise ContentError(f"private/runtime file cannot be published: {value}")
    return path


def canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_json(data: bytes) -> Any:
    """Reject ambiguous duplicate object keys, including inside signed metadata."""

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            if key in result:
                raise ContentError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    try:
        return json.loads(data, object_pairs_hook=pairs)
    except (ValueError, UnicodeError) as exc:
        raise ContentError("invalid content JSON") from exc


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ContentFile(StrictModel):
    sha256: Digest
    size: int = Field(ge=0, le=MAX_CONTENT_BYTES)


class Skill(StrictModel):
    id: Identifier
    name: str = Field(min_length=1, max_length=160)
    description: str = ""
    runtime_slug: str
    resource_mounts: list[str] = Field(default_factory=list)

    @field_validator("runtime_slug")
    @classmethod
    def validate_slug(cls, value: str) -> str:
        content_path(value)
        if "/" in value:
            raise ContentError("skill slug must be a single path component")
        return value

    @field_validator("resource_mounts")
    @classmethod
    def validate_mounts(cls, values: list[str]) -> list[str]:
        for value in values:
            content_path(value)
            if not value.startswith("tools/"):
                raise ContentError("skill resources must mount below tools/")
        return values


class SkillPackage(StrictModel):
    id: Identifier
    name: str = Field(min_length=1, max_length=160)
    description: str = ""
    skills: list[Identifier] = Field(min_length=1)


class AssetMount(StrictModel):
    source: str
    target: str

    @field_validator("source", "target")
    @classmethod
    def validate_path(cls, value: str) -> str:
        return distributable_path(value)


class ExpertTemplate(StrictModel):
    id: Identifier
    legacy_ids: list[Identifier] = Field(default_factory=list)
    name: str = Field(min_length=1, max_length=160)
    description: str = ""
    icon_name: str = "globe"
    color: str = "#1677ff"
    packages: list[Identifier] = Field(default_factory=list)
    skills: list[Identifier] = Field(default_factory=list)
    assets: list[AssetMount] = Field(default_factory=list)
    required_capabilities: list[str] = Field(default_factory=list)


class ContentCatalog(StrictModel):
    format: Literal[1] = CONTENT_FORMAT
    version: Version
    min_app_version: Version
    skills: list[Skill]
    packages: list[SkillPackage]
    experts: list[ExpertTemplate]
    files: dict[str, ContentFile]

    @model_validator(mode="after")
    def validate_graph(self) -> ContentCatalog:
        def unique(values: list[str], label: str) -> set[str]:
            if len({v.casefold() for v in values}) != len(values):
                raise ContentError(f"duplicate {label}")
            return set(values)

        skill_ids = unique([s.id for s in self.skills], "skill id")
        package_ids = unique([p.id for p in self.packages], "package id")
        expert_ids = unique([e.id for e in self.experts], "expert id")
        unique(
            [identifier for e in self.experts for identifier in [e.id, *e.legacy_ids]],
            "expert source identity",
        )
        unique([s.runtime_slug for s in self.skills], "runtime slug")
        unique(list(self.files), "file path")
        folded_files = {p.casefold() for p in self.files}
        if (
            len(self.files) > MAX_CONTENT_FILES
            or sum(f.size for f in self.files.values()) > MAX_CONTENT_BYTES
        ):
            raise ContentError("content size limit exceeded")
        for path in self.files:
            distributable_path(path)
            if any(str(p).casefold() in folded_files for p in PurePosixPath(path).parents):
                raise ContentError(f"file/directory collision: {path}")
            parts = path.split("/")
            if len(parts) < 2 or parts[0] not in {"skills", "experts", "shared"}:
                raise ContentError(f"unrecognized content root: {path}")
            if parts[0] == "skills" and (len(parts) < 3 or parts[1] not in skill_ids):
                raise ContentError(f"unknown skill path: {path}")
            if parts[0] == "experts" and (len(parts) < 3 or parts[1] not in expert_ids):
                raise ContentError(f"unknown expert path: {path}")
        for skill in self.skills:
            if f"skills/{skill.id}/SKILL.md" not in self.files:
                raise ContentError(f"missing SKILL.md: {skill.id}")
        resource_paths: list[str] = []
        for skill in self.skills:
            resource_paths.extend(skill.resource_mounts)
        unique(resource_paths, "resource mount")
        for first in resource_paths:
            if any(other.casefold().startswith(first.casefold() + "/") for other in resource_paths):
                raise ContentError("overlapping resource mounts")
        for package in self.packages:
            unique(package.skills, "package skill")
            if not set(package.skills) <= skill_ids:
                raise ContentError(f"unknown skill dependency: {package.id}")
        for expert in self.experts:
            unique(expert.packages, "expert package")
            unique(expert.skills, "expert skill")
            if not set(expert.packages) <= package_ids or not set(expert.skills) <= skill_ids:
                raise ContentError(f"unknown expert dependency: {expert.id}")
            unique([a.target for a in expert.assets], "expert asset target")
            for asset in expert.assets:
                if asset.source not in self.files:
                    raise ContentError(f"missing expert asset: {asset.source}")
                if asset.target not in {
                    "AGENTS.md",
                    "SOUL.md",
                    "IDENTITY.md",
                    "TOOLS.md",
                    "COMMON.md",
                    "资料清单.md",
                    ".kxcz/manifest.json",
                } and not asset.target.startswith("tools/"):
                    raise ContentError("expert assets must be company prompt or tool files")
                if any(
                    other.target.casefold().startswith(asset.target.casefold() + "/")
                    for other in expert.assets
                ):
                    raise ContentError("overlapping expert asset targets")
                if any(
                    asset.target.casefold().startswith(p.casefold() + "/")
                    or asset.target.casefold() == p.casefold()
                    for p in resource_paths
                ):
                    raise ContentError("expert asset shadows shared skill resources")
        return self


def inventory_files(root: Path) -> dict[str, ContentFile]:
    """Inventory a new source; the manifest itself is not included in its hashes."""
    files: dict[str, ContentFile] = {}
    total = 0
    if root.is_symlink() or root.is_junction():
        raise ContentError("content root cannot be a link")

    def walk_error(error: OSError) -> None:
        if isinstance(error, PermissionError):
            raise error
        raise ContentError("cannot read content directory") from error

    for directory, folders, names in os.walk(root, followlinks=False, onerror=walk_error):
        current = Path(directory)
        for name in folders + names:
            path = current / name
            if path.is_symlink() or path.is_junction():
                raise ContentError("content source cannot contain links")
        for name in sorted(names):
            path = current / name
            if not path.is_file():
                raise ContentError("content source must contain regular files")
            if path == root / "catalog.json":
                continue
            relative = distributable_path(path.relative_to(root).as_posix())
            if path.stat().st_size > MAX_CONTENT_BYTES - total:
                raise ContentError("content file exceeds size limit")
            data = path.read_bytes()
            files[relative] = ContentFile(sha256=sha256(data), size=len(data))
            total += len(data)
            if len(files) > MAX_CONTENT_FILES or total > MAX_CONTENT_BYTES:
                raise ContentError("content size limit exceeded")
    return files


def validate_skill_document(data: bytes, skill_id: str) -> None:
    try:
        metadata, body = parse_frontmatter(data.decode("utf-8-sig"))
    except UnicodeError as exc:
        raise ContentError(f"skill document must be UTF-8: {skill_id}") from exc
    if (
        not isinstance(metadata.get("name"), str)
        or not metadata["name"].strip()
        or not body.strip()
    ):
        raise ContentError(f"skill document requires a name and instructions: {skill_id}")


def validate_source(root: Path) -> ContentCatalog:
    """Return a catalog only if every declared file is present and unchanged."""
    if root.is_symlink() or root.is_junction():
        raise ContentError("content root cannot be a link")
    try:
        manifest = root / "catalog.json"
        if manifest.is_symlink() or manifest.stat().st_size > 8 * 1024 * 1024:
            raise ContentError("invalid manifest file")
        catalog = ContentCatalog.model_validate(parse_json(manifest.read_bytes()))
    except PermissionError:
        raise
    except (ValueError, OSError) as exc:
        raise ContentError("invalid catalog.json") from exc
    actual = inventory_files(root)
    if actual != catalog.files:
        missing = set(catalog.files) - set(actual)
        extra = set(actual) - set(catalog.files)
        changed = {n for n in actual.keys() & catalog.files.keys() if actual[n] != catalog.files[n]}
        raise ContentError(
            f"content differs from manifest: missing={len(missing)}, extra={len(extra)}, changed={len(changed)}"
        )
    for skill in catalog.skills:
        validate_skill_document((root / "skills" / skill.id / "SKILL.md").read_bytes(), skill.id)
    return catalog
