"""Compare two validated company catalogs without exposing their source material."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from typing import Literal
from unicodedata import category

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import Field, field_validator

from .catalog import (
    ContentCatalog,
    ContentError,
    ContentFile,
    Digest,
    Identifier,
    StrictModel,
    Version,
    canonical_json,
)
from .packages import package_id
from .release import key_id

type ItemKind = Literal["skill", "package", "expert"]
type ChangeReason = Literal["metadata", "files", "members", "dependencies"]
type _Key = tuple[ItemKind, str]


class ItemChange(StrictModel):
    """Public identifiers and labels only. ui_id matches the installed projection."""

    kind: ItemKind
    id: Identifier
    ui_id: str = Field(min_length=1, max_length=255)
    name: str = Field(min_length=1, max_length=160)
    change: Literal["added", "updated", "removed"]
    reasons: list[ChangeReason]
    package_ids: list[Identifier]

    @field_validator("ui_id", "name")
    @classmethod
    def validate_label(cls, value: str) -> str:
        if not value.strip() or any(category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in value):
            raise ValueError("invalid content item label")
        return value


@dataclass
class _Item:
    name: str
    ui_id: str
    metadata: dict[str, object]
    files: dict[tuple[str, str], ContentFile] = field(default_factory=dict)
    members: set[_Key] = field(default_factory=set)
    package_ids: list[str] = field(default_factory=list)


def _index(catalog: ContentCatalog) -> dict[_Key, _Item]:
    items: dict[_Key, _Item] = {}
    for skill in catalog.skills:
        metadata = skill.model_dump()
        metadata["resource_mounts"] = sorted(skill.resource_mounts)
        items["skill", skill.id] = _Item(skill.name, skill.runtime_slug, metadata)
    for path, digest in catalog.files.items():
        if path.startswith("skills/"):
            _, skill_id, relative = path.split("/", 2)
            items["skill", skill_id].files[path, relative] = digest

    for package in catalog.packages:
        items["package", package.id] = _Item(
            package.name,
            package_id(package.id),
            package.model_dump(exclude={"skills"}),
            members={("skill", skill_id) for skill_id in package.skills},
        )
        for skill_id in package.skills:
            items["skill", skill_id].package_ids.append(package.id)

    for expert in catalog.experts:
        metadata = expert.model_dump(exclude={"skills", "packages", "assets"})
        metadata["legacy_ids"] = sorted(expert.legacy_ids)
        metadata["required_capabilities"] = sorted(expert.required_capabilities)
        members: set[_Key] = {("package", pkg_id) for pkg_id in expert.packages}
        members.update(("skill", skill_id) for skill_id in expert.skills)
        # Match workspace_update.expert_groups: the starting workspace gets all skills.
        if expert.id == "kxcz-general-assistant":
            members.update(("skill", skill.id) for skill in catalog.skills)
        items["expert", expert.id] = _Item(
            expert.name,
            expert.id,
            metadata,
            files={(a.source, a.target): catalog.files[a.source] for a in expert.assets},
            members=members,
        )
    return items


def catalog_changes(before: ContentCatalog | None, after: ContentCatalog) -> list[ItemChange]:
    """Diff by kind and stable ID, propagating changes from leaves to their consumers."""
    previous = _index(before) if before is not None else {}
    current = _index(after)
    changes: list[ItemChange] = []
    affected: set[_Key] = set()
    order = {"skill": 0, "package": 1, "expert": 2}
    for key in sorted(previous.keys() | current.keys(), key=lambda k: (order[k[0]], k[1])):
        old, new = previous.get(key), current.get(key)
        reasons: list[ChangeReason] = []
        if old and new:
            if old.metadata != new.metadata:
                reasons.append("metadata")
            if old.files != new.files:
                reasons.append("files")
            if old.members != new.members:
                reasons.append("members")
            if affected.intersection(old.members & new.members):
                reasons.append("dependencies")
            if not reasons:
                continue
        affected.add(key)
        item = new or previous[key]
        changes.append(
            ItemChange(
                kind=key[0],
                id=key[1],
                ui_id=(old or item).ui_id,
                name=item.name,
                change="removed" if new is None else "added" if old is None else "updated",
                reasons=reasons,
                package_ids=sorted(item.package_ids),
            )
        )
    return changes


class ContentChanges(StrictModel):
    """Customer-facing comparison of two immutable, accessible content versions."""

    from_version: Version | None
    to_version: Version
    items: list[ItemChange]

    def signing_bytes(self) -> bytes:
        # Domain separation: a comparison can never authorize an installation.
        return b"KXCZ-CONTENT-CHANGES-v1\x00" + canonical_json(self.model_dump())


class SignedChanges(StrictModel):
    changes: ContentChanges
    key_id: Digest
    signature: str = Field(min_length=88, max_length=88)

    @classmethod
    def sign(cls, changes: ContentChanges, key: Ed25519PrivateKey) -> SignedChanges:
        return cls(
            changes=changes,
            key_id=key_id(key.public_key()),
            signature=base64.b64encode(key.sign(changes.signing_bytes())).decode("ascii"),
        )

    def verify(self, trusted_keys: dict[str, Ed25519PublicKey]) -> ContentChanges:
        key = trusted_keys.get(self.key_id)
        if key is None or key_id(key) != self.key_id:
            raise ContentError("untrusted content comparison")
        try:
            key.verify(
                base64.b64decode(self.signature, validate=True), self.changes.signing_bytes()
            )
        except (ValueError, InvalidSignature) as exc:
            raise ContentError("invalid content comparison signature") from exc
        return self.changes
