"""Company publishing workflow. Account authorization belongs to the caller."""

from __future__ import annotations

import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from octop.infra.utils.frontmatter import _find_frontmatter, parse_frontmatter

from .bundle import read_bounded
from .catalog import (
    OPPORTUNITY_PUBLIC,
    ContentCatalog,
    ContentError,
    canonical_json,
    content_path,
    parse_json,
    sha256,
    validate_skill_document,
    validate_source,
)
from .changes import ContentChanges, SignedChanges, catalog_changes
from .release import (
    MAX_MANIFEST_BYTES,
    build_release,
    inspect_archive,
    key_id,
    verify_descriptor,
    version_tuple,
)
from .storage import atomic_json, atomic_new_tree, content_lock, store_path, write_new_tree

Channel = Literal["test", "stable"]


@lru_cache(maxsize=3)
def _validated_catalog(raw: bytes, version: str, digest: str) -> ContentCatalog:
    """Reuse parsing for the active pilot, stable and previous signed manifests.

    Only immutable inputs are cache keys. Re-read the bytes and re-check account
    access and the signature on every call. Callers treat this catalog as read-only.
    """
    catalog = ContentCatalog.model_validate(parse_json(raw))
    if catalog.version != version or sha256(canonical_json(catalog.model_dump())) != digest:
        raise ContentError("released catalog identity changed")
    return catalog


class ContentPublisher:
    """An immutable release store with revision-checked drafts and explicit promotion."""

    def __init__(self, root: Path, signing_key: Ed25519PrivateKey) -> None:
        self.root = store_path(root)
        self.signing_key = signing_key

    def _state(self) -> dict[str, Any]:
        path = self.root / "state.json"
        if not path.exists():
            return {
                "sequence": 0,
                "drafts": {},
                "releases": {},
                "channels": {"test": None, "stable": None},
                "receipts": {},
            }
        value: dict[str, Any] = parse_json(path.read_bytes())
        return value

    def _save(self, state: dict[str, Any]) -> None:
        atomic_json(self.root / "state.json", state)

    def overview(self) -> dict[str, Any]:
        state = self._state()
        return {
            **state,
            "drafts": list(state["drafts"].values()),
            "releases": list(state["releases"].values()),
            "receipts": list(state["receipts"].values()),
        }

    def import_draft(self, payload: bytes) -> dict[str, Any]:
        """Import a complete, validated catalog ZIP. It is not yet downloadable by customers."""
        catalog, files = inspect_archive(payload)
        draft_id = uuid.uuid4().hex
        revision = uuid.uuid4().hex
        with content_lock(self.root):
            state = self._state()
            write_new_tree(self.root / "drafts" / draft_id / revision, files)
            row = {
                "id": draft_id,
                "revision": revision,
                "version": catalog.version,
                "updated_at": int(time.time()),
            }
            state["drafts"][draft_id] = row
            self._save(state)
        return row

    def draft(self, draft_id: str) -> tuple[dict[str, Any], ContentCatalog, Path]:
        row = self._state()["drafts"].get(draft_id)
        if row is None:
            raise ContentError("draft not found")
        path = self.root / "drafts" / row["id"] / row["revision"]
        return row, validate_source(path), path

    def edit_draft(
        self,
        draft_id: str,
        revision: str,
        *,
        metadata: dict[str, Any] | None = None,
        replacements: dict[str, bytes] | None = None,
    ) -> dict[str, Any]:
        """Copy-on-write drafts: stale editors fail and a failed save leaves the old draft intact."""
        with content_lock(self.root):
            row, catalog, source = self.draft(draft_id)
            if row["revision"] != revision:
                raise ContentError("draft changed; reload before saving")
            files = {name: (source / name).read_bytes() for name in catalog.files}
            for name, data in (replacements or {}).items():
                content_path(name)
                if name not in files:
                    raise ContentError(
                        "use a complete catalog upload when adding or removing files"
                    )
                files[name] = data
            changed = dict(metadata) if metadata is not None else catalog.model_dump()
            # Keep the runtime SKILL.md metadata and the operator's catalog in agreement.
            old_skills = {skill.id: skill for skill in catalog.skills}
            for skill in changed["skills"]:
                name = f"skills/{skill['id']}/SKILL.md"
                if name not in files or skill["id"] not in old_skills:
                    continue
                validate_skill_document(files[name], skill["id"])
                text = files[name].decode("utf-8-sig")
                frontmatter, body = parse_frontmatter(text)
                if name in (replacements or {}):
                    skill["name"] = frontmatter["name"]
                    skill["description"] = str(frontmatter.get("description", ""))
                elif any(
                    skill.get(field, "") != getattr(old_skills[skill["id"]], field)
                    for field in ("name", "description")
                ):
                    frontmatter.update(name=skill["name"], description=skill.get("description", ""))
                    if "display_name" in frontmatter:
                        frontmatter["display_name"] = skill["name"]
                    positions = _find_frontmatter(text)
                    assert positions is not None  # validate_skill_document checked the fence
                    prefix = text[: positions[0]]
                    files[name] = (
                        prefix
                        + "---\n"
                        + yaml.safe_dump(frontmatter, allow_unicode=True, sort_keys=False)
                        + "---\n"
                        + body
                    ).encode("utf-8")
            changed["files"] = {
                name: {"sha256": sha256(data), "size": len(data)} for name, data in files.items()
            }
            next_catalog = ContentCatalog.model_validate(changed)
            for skill in next_catalog.skills:
                validate_skill_document(files[f"skills/{skill.id}/SKILL.md"], skill.id)
            files["catalog.json"] = canonical_json(next_catalog.model_dump())
            next_revision = uuid.uuid4().hex
            write_new_tree(self.root / "drafts" / draft_id / next_revision, files)
            state = self._state()
            row = {
                **row,
                "revision": next_revision,
                "version": next_catalog.version,
                "updated_at": int(time.time()),
            }
            state["drafts"][draft_id] = row
            self._save(state)
            return row

    def text_file(self, draft_id: str, path: str) -> dict[str, Any]:
        row, catalog, root = self.draft(draft_id)
        content_path(path)
        if path not in catalog.files or catalog.files[path].size > 1_000_000:
            raise ContentError("not an editable text file")
        return {
            "path": path,
            "text": (root / path).read_text(encoding="utf-8"),
            "revision": row["revision"],
        }

    def edit_expert(
        self, draft_id: str, revision: str, expert_id: str, fields: dict[str, Any]
    ) -> dict[str, Any]:
        _, catalog, source = self.draft(draft_id)
        metadata = catalog.model_dump()
        expert = next((e for e in metadata["experts"] if e["id"] == expert_id), None)
        if expert is None or set(fields) - {
            "name",
            "description",
            "icon_name",
            "packages",
            "skills",
        }:
            raise ContentError("invalid expert update")
        expert.update(fields)
        replacements = {}
        asset = next((a for a in expert["assets"] if a["target"] == ".kxcz/manifest.json"), None)
        if asset:
            manifest = parse_json((source / asset["source"]).read_bytes())
            manifest.update(
                label={"zh": expert["name"], "en": expert["name"]},
                description={"zh": expert["description"], "en": expert["description"]},
                icon_name=expert["icon_name"],
            )
            replacements[asset["source"]] = canonical_json(manifest)
        return self.edit_draft(draft_id, revision, metadata=metadata, replacements=replacements)

    def preview(self, draft_id: str) -> dict[str, Any]:
        _, catalog, _ = self.draft(draft_id)
        state = self._state()
        version = state["channels"]["stable"]
        previous = validate_source(self.root / "releases" / version / "source") if version else None
        old = previous.files if previous else {}
        return {
            "version": catalog.version,
            "previous_version": version,
            "skills": len(catalog.skills),
            "packages": len(catalog.packages),
            "experts": len(catalog.experts),
            "items": catalog_changes(previous, catalog),
            "added": sorted(set(catalog.files) - set(old)),
            "removed": sorted(set(old) - set(catalog.files)),
            "changed": sorted(
                n for n in catalog.files.keys() & old.keys() if catalog.files[n] != old[n]
            ),
            "metadata_changed": previous is None
            or catalog.model_dump(exclude={"files", "version"})
            != previous.model_dump(exclude={"files", "version"}),
        }

    def publish_test(self, draft_id: str, revision: str, *, notes: str) -> dict[str, Any]:
        with content_lock(self.root):
            row, catalog, source = self.draft(draft_id)
            if row["revision"] != revision:
                raise ContentError("draft changed; reload before publishing")
            state = self._state()
            if catalog.version in state["releases"]:
                raise ContentError("released versions are immutable; choose a new version")
            if state["releases"] and version_tuple(catalog.version) <= max(
                version_tuple(v) for v in state["releases"]
            ):
                raise ContentError("new release version must increase")
            payload, signed = build_release(source, self.signing_key)
            destination = self.root / "releases" / catalog.version
            # Unreferenced complete directories can result from a process stopping before state commit.
            # Never overwrite them; an operator can inspect the orphan and use a new version.
            released_files = {
                f"source/{name}": (source / name).read_bytes()
                for name in ["catalog.json", *catalog.files]
            }
            released_files.update(
                {"content.zip": payload, "release.json": canonical_json(signed.model_dump())}
            )
            atomic_new_tree(destination, released_files)
            release = {
                "version": catalog.version,
                "status": "test",
                "notes": notes[:4000],
                "created_at": int(time.time()),
                "signature": signed.model_dump(),
            }
            state["releases"][catalog.version] = release
            state["channels"]["test"] = catalog.version
            state["sequence"] += 1
            self._save(state)
            return release

    def transition(self, version: str, action: Literal["promote", "withdraw", "restore"]) -> None:
        with content_lock(self.root):
            state = self._state()
            row = state["releases"].get(version)
            if row is None:
                raise ContentError("release not found")
            state.setdefault("pilots", {}).pop(version, None)
            if action == "promote":
                if row["status"] == "withdrawn":
                    raise ContentError("restore the release to test before promotion")
                current = state["channels"]["stable"]
                if current and version_tuple(version) < version_tuple(current):
                    raise ContentError(
                        "publish a newer corrective release instead of downgrading customers"
                    )
                row["status"] = "stable"
                state["channels"]["stable"] = version
            elif action == "withdraw":
                row["status"] = "withdrawn"
                for channel, head in state["channels"].items():
                    if head == version:
                        state["channels"][channel] = None
            elif action == "restore":
                if row["status"] != "withdrawn":
                    raise ContentError("only withdrawn releases can be restored")
                row["status"] = "test"
                state["channels"]["test"] = version
            else:
                raise ContentError("unknown release action")
            state["sequence"] += 1
            self._save(state)

    def latest(self, channel: Channel = "stable") -> dict[str, Any]:
        if channel not in {"stable", "test"}:
            raise ContentError("unknown release channel")
        state = self._state()
        version = state["channels"][channel]
        return {
            "sequence": state["sequence"],
            "channel": channel,
            "release": state["releases"].get(version),
        }

    def set_pilot(self, version: str, accounts: list[str], expected_sequence: int) -> None:
        with content_lock(self.root):
            state = self._state()
            if state["sequence"] != expected_sequence:
                raise ContentError("release changed; refresh before editing pilots")
            row = state["releases"].get(version)
            stable = state["channels"]["stable"]
            if (
                not row
                or row["status"] != "test"
                or not stable
                or version_tuple(version) <= version_tuple(stable)
            ):
                raise ContentError("pilot requires a signed test release newer than stable")
            pilots = state.setdefault("pilots", {})
            if any(
                set(ids).intersection(accounts)
                for v, ids in pilots.items()
                if v != version and version_tuple(v) > version_tuple(stable)
            ):
                raise ContentError("account already enrolled in a different pilot")
            if accounts:
                pilots[version] = sorted(set(accounts))
            else:
                pilots.pop(version, None)
            state["sequence"] += 1
            self._save(state)

    @staticmethod
    def _pilot(state: dict[str, Any], version: str, account_id: str | None) -> bool:
        stable = state["channels"]["stable"]
        return bool(
            account_id
            and stable
            and state["releases"].get(version, {}).get("status") == "test"
            and account_id in state.get("pilots", {}).get(version, [])
            and version_tuple(version) > version_tuple(stable)
        )

    @staticmethod
    def _compatible(catalog: ContentCatalog, client: tuple[int, ...], public_lookup: bool) -> bool:
        # Early 1.0.6 builds have the original opportunity tool but no public lookups.
        # Never infer support for a new tool action from the app version alone.
        return version_tuple(catalog.min_app_version) <= client and (
            public_lookup
            or not any(OPPORTUNITY_PUBLIC in e.required_capabilities for e in catalog.experts)
        )

    def _customer_head(
        self, state: dict[str, Any], account_id: str, app_version: str | None, public_lookup: bool
    ) -> ContentCatalog | None:
        # 1.0.5 clients do not send a version. This hint can only narrow the
        # requesting account's already authorized releases, never extend access.
        client = version_tuple("1.0.5" if app_version is None else app_version)
        stable = state["channels"]["stable"]
        if not stable:
            # Withdrawing the channel head intentionally suspends distribution.
            return None
        for version in state.get("pilots", {}):
            if self._pilot(state, version, account_id):
                candidate = self._release_catalog(state, version, account_id)
                if self._compatible(candidate, client, public_lookup):
                    return candidate
                break
        current = self._release_catalog(state, stable, account_id)
        if self._compatible(current, client, public_lookup):
            return current
        # Consult history only for incompatible devices. Retired pilots, tests,
        # withdrawn releases and anything above the stable pointer are ineligible.
        boundary = version_tuple(stable)
        earlier = (
            version
            for version, row in state["releases"].items()
            if row["status"] == "stable" and version_tuple(version) < boundary
        )
        for version in sorted(earlier, key=version_tuple, reverse=True):
            candidate = self._release_catalog(state, version, account_id)
            if self._compatible(candidate, client, public_lookup):
                return candidate
        return None

    def customer_latest(
        self, account_id: str, *, app_version: str | None = None, public_lookup: bool = False
    ) -> dict[str, Any]:
        state = self._state()
        current = self._customer_head(state, account_id, app_version, public_lookup)
        row = state["releases"][current.version] if current else None
        # Installed clients accept only stable on the wire; never alter the global channel.
        return {
            "sequence": state["sequence"],
            "channel": "stable",
            "release": {**row, "status": "stable"} if row else None,
        }

    def _release_catalog(
        self, state: dict[str, Any], version: str, account_id: str
    ) -> ContentCatalog:
        # Read only the manifest. A signed descriptor authenticates its file inventory,
        # without opening hundreds of megabytes of archive content on every check.
        row = self._accessible_release(state, version, account_id)
        public_key = self.signing_key.public_key()
        descriptor = verify_descriptor(
            canonical_json(row["signature"]), {key_id(public_key): public_key}
        ).release
        if descriptor.version != version:
            raise ContentError("released catalog identity changed")
        path = self.root / "releases" / version / "source" / "catalog.json"
        return _validated_catalog(
            read_bounded(path, MAX_MANIFEST_BYTES), version, descriptor.catalog_sha256
        )

    def customer_changes(
        self,
        account_id: str,
        from_version: str | None,
        version: str,
        *,
        app_version: str | None = None,
        public_lookup: bool = False,
    ) -> SignedChanges:
        """Compare the requesting device's baseline directly to its current eligible head."""
        state = self._state()
        current = self._customer_head(state, account_id, app_version, public_lookup)
        if current is None or version != current.version:
            raise ContentError("release changed; check again")
        if from_version is not None and version_tuple(from_version) >= version_tuple(version):
            raise ContentError("comparison requires a newer version")
        previous = self._release_catalog(state, from_version, account_id) if from_version else None
        if previous and not self._compatible(
            previous, version_tuple(app_version or "1.0.5"), public_lookup
        ):
            raise ContentError("release unavailable")
        changes = ContentChanges(
            from_version=from_version, to_version=version, items=catalog_changes(previous, current)
        )
        return SignedChanges.sign(changes, self.signing_key)

    def stable_releases(
        self,
        before: str,
        *,
        limit: int = 50,
        account_id: str | None = None,
        app_version: str | None = None,
        public_lookup: bool = False,
    ) -> dict[str, Any]:
        """Bounded customer history; never include drafts, receipts or test releases."""
        boundary = version_tuple(before)
        if not 1 <= limit <= 50:
            raise ContentError("invalid release history limit")
        state = self._state()
        candidates = sorted(
            (
                row
                for row in state["releases"].values()
                if row["status"] == "stable" and version_tuple(row["version"]) < boundary
            ),
            key=lambda row: version_tuple(row["version"]),
            reverse=True,
        )
        rows = []
        client = version_tuple(app_version or "1.0.5")
        for row in candidates:
            if account_id is not None and not self._compatible(
                self._release_catalog(state, row["version"], account_id), client, public_lookup
            ):
                continue
            rows.append(row)
            if len(rows) > limit:
                break
        return {
            "releases": rows[:limit],
            "next_before": rows[limit - 1]["version"] if len(rows) > limit else None,
        }

    def stable_release(
        self,
        version: str,
        *,
        account_id: str | None = None,
        app_version: str | None = None,
        public_lookup: bool = False,
    ) -> dict[str, Any]:
        state = self._state()
        if account_id is not None:
            self._require_compatible(state, version, account_id, app_version, public_lookup)
        return self._accessible_release(state, version, account_id)

    def _require_compatible(
        self,
        state: dict[str, Any],
        version: str,
        account_id: str,
        app_version: str | None,
        public_lookup: bool,
    ) -> None:
        catalog = self._release_catalog(state, version, account_id)
        if not self._compatible(catalog, version_tuple(app_version or "1.0.5"), public_lookup):
            raise ContentError("release unavailable")

    def _accessible_release(
        self, state: dict[str, Any], version: str, account_id: str | None
    ) -> dict[str, Any]:
        version_tuple(version)
        row = state["releases"].get(version)
        if row and self._pilot(state, version, account_id):
            return {**row, "status": "stable"}
        if row is None or row["status"] != "stable":
            raise ContentError("release unavailable")
        return dict(row)

    def download(
        self,
        version: str,
        *,
        test_access: bool = False,
        account_id: str | None = None,
        app_version: str | None = None,
        public_lookup: bool = False,
    ) -> tuple[bytes, bytes]:
        with content_lock(self.root):
            state = self._state()
            row = state["releases"].get(version)
            if (
                not row
                or row["status"] == "withdrawn"
                or (
                    row["status"] == "test"
                    and not test_access
                    and not self._pilot(state, version, account_id)
                )
            ):
                raise ContentError("release unavailable")
            if account_id is not None:
                self._require_compatible(state, version, account_id, app_version, public_lookup)
            root = self.root / "releases" / row["version"]
            return (root / "content.zip").read_bytes(), (root / "release.json").read_bytes()

    def record_receipt(
        self, identity: dict[str, Any], *, version: str, status: str, error_code: str = ""
    ) -> None:
        """Identity comes from the company account service; accept no arbitrary telemetry."""
        if status not in {"downloaded", "installed", "failed", "restored"} or error_code not in {
            "",
            "network",
            "integrity",
            "incompatible",
            "busy",
            "install",
            "personal_conflict",
        }:
            raise ContentError("invalid content receipt")
        version_tuple(version)
        row = {
            "account_id": identity["account_id"],
            "member_id": identity["member_id"],
            "session_id": identity["session_id"],
            "account_name": identity.get("account_name", identity["account_id"]),
            "username": identity.get("username", ""),
            "device_name": identity.get("device_name", ""),
            "version": version,
            "status": status,
            "error_code": error_code,
            "updated_at": int(time.time()),
        }
        with content_lock(self.root):
            state = self._state()
            if version not in state["releases"]:
                raise ContentError("unknown receipt version")
            receipt_key = [
                row["account_id"],
                row["member_id"],
                identity.get("device_id", row["session_id"]),
            ]
            state["receipts"][sha256(canonical_json(receipt_key))] = row
            self._save(state)
