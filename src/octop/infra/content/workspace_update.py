"""Recoverable company-content updates through BackendWorkspace only.

The application caller must reserve the expert against new tasks and editor writes for
the whole operation, and reload it after success. This module never touches its model,
name, account, chat history or customer files.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable
from pathlib import Path
from typing import Any

from octop_harness.backends.workspace import BackendWorkspace

from .catalog import ContentError, sha256
from .release import VerifiedRelease, version_tuple
from .storage import atomic_bytes, atomic_json, content_lock, store_path

_EXPERT_MANIFEST = ".kxcz/manifest.json"
_EXPERT_METADATA_GROUP = "expert-metadata"


def expert_groups(release: VerifiedRelease, expert_id: str) -> dict[str, dict[str, bytes]]:
    catalog = release.catalog
    expert = next((e for e in catalog.experts if e.id == expert_id), None)
    if expert is None:
        raise ContentError("expert template not in release")
    # The company starting workspace exposes every bundled company skill. Specialists
    # retain their curated selection; all copies still follow the same signed source.
    selected = (
        {skill.id for skill in catalog.skills}
        if expert.id == "kxcz-general-assistant"
        else set(expert.skills)
    )
    for package in catalog.packages:
        if package.id in expert.packages:
            selected.update(package.skills)
    assets = {a.target: release.files[a.source] for a in expert.assets}
    metadata = assets.pop(_EXPERT_MANIFEST, None)
    groups = {"expert": assets}
    if metadata is not None:
        groups[_EXPERT_METADATA_GROUP] = {_EXPERT_MANIFEST: metadata}
    groups.update(skill_groups(release, selected))
    return groups


def skill_groups(release: VerifiedRelease, selected: set[str]) -> dict[str, dict[str, bytes]]:
    """Use the same skill payload for experts and independently installed skills."""
    groups = {}
    for skill in release.catalog.skills:
        if skill.id not in selected:
            continue
        prefix = f"skills/{skill.id}/"
        files: dict[str, bytes] = {}
        for path, data in release.files.items():
            if path.startswith(prefix):
                relative = path[len(prefix) :]
                files[f"skills/{skill.runtime_slug}/{relative}"] = data
                for mount in skill.resource_mounts:
                    files[f"{mount}/{relative}"] = data
        groups[f"skill:{skill.id}"] = files
    return groups


def digest_optional(data: bytes | None) -> str | None:
    return sha256(data) if data is not None else None


async def _complete_batch[T](operations: list[Awaitable[T]]) -> list[T]:
    """Drain storage work before cancellation can start rollback or release admission."""
    pending = asyncio.gather(*operations, return_exceptions=True)
    cancelled = False
    while True:
        try:
            results = await asyncio.shield(pending)
            break
        except asyncio.CancelledError:
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError
    values = []
    for result in results:
        if isinstance(result, BaseException):
            raise result
        values.append(result)
    return values


async def _read_files(workspace: BackendWorkspace, paths: list[str]) -> dict[str, bytes | None]:
    result: dict[str, bytes | None] = {}
    for offset in range(0, len(paths), 8):
        batch = paths[offset : offset + 8]
        values = await _complete_batch([workspace.adownload_bytes(path) for path in batch])
        result.update(zip(batch, values, strict=True))
    return result


class WorkspaceContent:
    """Each installation has its own baseline and recovery journal outside the workspace."""

    def __init__(self, state_dir: Path) -> None:
        self.root = store_path(state_dir)

    def state(self) -> dict[str, Any]:
        from .catalog import parse_json

        path = self.root / "state.json"
        return (
            parse_json(path.read_bytes())
            if path.exists()
            else {"version": None, "expert_id": None, "groups": {}, "detached": []}
        )

    def skill_sources(self) -> dict[str, dict[str, str]]:
        """Project only the committed company bindings, never personal workspace paths."""
        state = self.state()
        version = state.get("version")
        if not isinstance(version, str):
            return {}
        detached = set(state["detached"])
        result = {}
        for group, files in state["groups"].items():
            if not group.startswith("skill:") or group in detached:
                continue
            for path, digest in files.items():
                parts = path.split("/")
                if digest and len(parts) == 3 and parts[0] == "skills" and parts[2] == "SKILL.md":
                    result[parts[1]] = {"id": group.removeprefix("skill:"), "version": version}
        return result

    async def _recover(self, workspace: BackendWorkspace) -> None:
        from .catalog import parse_json

        path = self.root / "pending.json"
        if not path.exists():
            return
        journal = parse_json(await asyncio.to_thread(path.read_bytes))
        if (await asyncio.to_thread(self.state)).get("transaction") == journal["id"]:
            await asyncio.to_thread(path.unlink)
            return
        conflicts = []
        for entry in reversed(journal["entries"]):
            current = await workspace.adownload_bytes(entry["path"])
            observed = digest_optional(current)
            if observed == entry["before"]:
                continue
            if observed != entry["after"]:
                conflicts.append(entry["path"])
                continue
            if entry["before"] is None:
                await workspace.adelete(entry["path"])
            else:
                backup = self.root / "backups" / journal["id"] / entry["before"]
                data = await asyncio.to_thread(backup.read_bytes)
                if sha256(data) != entry["before"]:
                    raise ContentError("content recovery backup corrupted")
                await workspace.aupload_bytes(entry["path"], data)
            if digest_optional(await workspace.adownload_bytes(entry["path"])) != entry["before"]:
                raise ContentError("content recovery write failed")
        if conflicts:
            raise ContentError("recovery found newer personal edits; manual review required")
        await asyncio.to_thread(path.unlink)

    async def _commit(self, workspace: BackendWorkspace) -> None:
        from .catalog import parse_json

        path = self.root / "pending.json"
        if not path.exists():
            return
        journal = parse_json(await asyncio.to_thread(path.read_bytes))
        current = await _read_files(workspace, [entry["path"] for entry in journal["entries"]])
        for entry in journal["entries"]:
            if digest_optional(current[entry["path"]]) != entry["after"]:
                raise ContentError("prepared content changed before activation")
        await asyncio.to_thread(atomic_json, self.root / "state.json", journal["state"])
        await asyncio.to_thread(path.unlink)

    async def commit(self, workspace: BackendWorkspace) -> None:
        """Finalize a prepared installation after the coordinator's durable commit decision."""
        with content_lock(self.root):
            await self._commit(workspace)

    async def recover(self, workspace: BackendWorkspace) -> None:
        with content_lock(self.root):
            await self._recover(workspace)

    async def apply(
        self,
        workspace: BackendWorkspace,
        release: VerifiedRelease,
        expert_id: str | None,
        *,
        skill_ids: set[str] | None = None,
        baseline_release: VerifiedRelease | None = None,
        allow_downgrade: bool = False,
        personal_skill_ids: set[str] | None = None,
        defer_commit: bool = False,
        shared_source: Path | None = None,
    ) -> dict[str, Any]:
        with content_lock(self.root):
            await self._recover(workspace)
            previous = await asyncio.to_thread(self.state)
            if previous["expert_id"] not in {None, expert_id}:
                raise ContentError("workspace already follows a different expert")
            if (
                previous["version"]
                and version_tuple(release.catalog.version) < version_tuple(previous["version"])
                and not allow_downgrade
            ):
                raise ContentError("explicit restore is required for an older version")
            retained_expert = expert_id is not None and not any(
                expert.id == expert_id for expert in release.catalog.experts
            )
            if retained_expert and not allow_downgrade:
                raise ContentError("expert template not in release")
            incoming = (
                await asyncio.to_thread(expert_groups, release, expert_id)
                if expert_id is not None and not retained_expert
                else {}
            )
            if skill_ids and not retained_expert:
                incoming.update(await asyncio.to_thread(skill_groups, release, skill_ids))
            personal = {}
            if personal_skill_ids:
                if not allow_downgrade or baseline_release is None:
                    raise ContentError("personal restore copies require a verified baseline")
                personal = await asyncio.to_thread(
                    skill_groups, baseline_release, personal_skill_ids
                )
                incoming.update(personal)
            reference = {}
            if baseline_release:
                if expert_id and any(e.id == expert_id for e in baseline_release.catalog.experts):
                    reference = await asyncio.to_thread(expert_groups, baseline_release, expert_id)
                reference.update(
                    await asyncio.to_thread(skill_groups, baseline_release, skill_ids or set())
                )
            detached = set(previous["detached"])
            ownership = {group: dict(files) for group, files in previous["groups"].items()}
            # Older clients recorded instructions and presentation metadata together.
            # Split their baseline without reclaiming a previously detached group.
            if _EXPERT_MANIFEST in ownership.get("expert", {}):
                ownership[_EXPERT_METADATA_GROUP] = {
                    _EXPERT_MANIFEST: ownership["expert"].pop(_EXPERT_MANIFEST)
                }
            if (
                "expert" in detached
                and _EXPERT_METADATA_GROUP in incoming.keys() | ownership.keys()
            ):
                detached.add(_EXPERT_METADATA_GROUP)
            if allow_downgrade:
                # Content introduced after the target release remains a personal copy.
                # Never erase a newer-only expert or a separately installed newer skill.
                detached.update(ownership.keys() - incoming.keys())
            changes: list[tuple[str, bytes | None, bytes | None]] = []
            shared_files: dict[str, dict[str, str]] = {}
            from .shared_workspace import SharedWorkspace

            for group in sorted(incoming.keys() | ownership.keys()):
                if group in detached:
                    continue
                baseline = ownership.get(group, {})
                target = incoming.get(group, {})
                if (
                    shared_source is not None
                    and isinstance(workspace, SharedWorkspace)
                    and not previous["version"]
                    and group.startswith("skill:")
                ):
                    skill_id = group.removeprefix("skill:")
                    skill = next(s for s in release.catalog.skills if s.id == skill_id)
                    prefixes = [
                        f"skills/{skill.runtime_slug}/",
                        *(f"{m}/" for m in skill.resource_mounts),
                    ]
                    for path, data in target.items():
                        prefix = next(p for p in prefixes if path.startswith(p))
                        shared_files[workspace.system_rel(path)] = {
                            "path": f"skills/{skill_id}/{path[len(prefix) :]}",
                            "sha256": sha256(data),
                        }
                    ownership[group] = {path: sha256(data) for path, data in target.items()}
                    continue
                prior = reference.get(group, {}) if group not in ownership else {}
                current = await _read_files(
                    workspace, sorted(baseline.keys() | target.keys() | prior.keys())
                )
                if any(
                    digest_optional(data) != baseline.get(path)
                    and data != target.get(path)
                    and not (path in prior and data == prior[path])
                    for path, data in current.items()
                ):
                    detached.add(group)
                    continue
                changes.extend(
                    (path, data, target.get(path))
                    for path, data in current.items()
                    if data != target.get(path)
                )
                ownership[group] = {path: sha256(data) for path, data in target.items()}
            # Mark newly materialized package skills personal only after preparing their
            # writes; marking them earlier would skip the initial copy altogether.
            detached.update(personal.keys())
            transaction = uuid.uuid4().hex
            entries = []
            # The backup key is the digest within this transaction. Keep a journal
            # entry for each mount, but durably write identical bytes only once.
            backed_up: set[str] = set()
            for path, before, after in changes:
                before_hash = digest_optional(before)
                if before is not None and before_hash is not None and before_hash not in backed_up:
                    await asyncio.to_thread(
                        atomic_bytes, self.root / "backups" / transaction / before_hash, before
                    )
                    backed_up.add(before_hash)
                entries.append(
                    {"path": path, "before": before_hash, "after": digest_optional(after)}
                )
            state = {
                "version": release.catalog.version,
                "expert_id": expert_id,
                "groups": ownership,
                "detached": sorted(detached),
                "extra_skills": sorted(skill_ids or set()),
                "transaction": transaction,
            }
            await asyncio.to_thread(
                atomic_json,
                self.root / "pending.json",
                {"id": transaction, "entries": entries, "state": state},
            )
            if shared_files and isinstance(workspace, SharedWorkspace):
                assert shared_source is not None
                await asyncio.to_thread(workspace.resources.prepare, shared_source, shared_files)

            async def check_batch(
                batch: list[tuple[str, bytes | None, bytes | None]], *, after: bool
            ) -> None:
                files = await _read_files(workspace, [path for path, _, _ in batch])
                if any(files[path] != (new if after else old) for path, old, new in batch):
                    if after:
                        raise ContentError("workspace content write failed")
                    raise ContentError("workspace changed while updating")

            async def change_batch(batch: list[tuple[str, bytes | None, bytes | None]]) -> None:
                # Decide which paths are public before the read check. A late private
                # copy must abort retirement, never turn a mask into a disk deletion.
                retiring: dict[str, str] = {}
                snapshot: dict[str, Any] = {}
                if isinstance(workspace, SharedWorkspace) and any(
                    after is None for _, _, after in batch
                ):
                    snapshot = await asyncio.to_thread(workspace.resources.data)
                    mapped = snapshot.get("files", {})
                    for path, _, after in batch:
                        if after is None and (key := workspace.system_rel(path)) in mapped:
                            retiring[path] = key
                await check_batch(batch, after=False)
                if retiring:
                    assert isinstance(workspace, SharedWorkspace)
                    await asyncio.to_thread(
                        workspace.resources.retire_shared_files, list(retiring.values()), snapshot
                    )
                # Backend directory creation need not be concurrency-safe. Serialize
                # writes while parallelizing the much more expensive read checks.
                for path, _, after in batch:
                    if path in retiring:
                        continue
                    if after is None:
                        await workspace.adelete(path)
                    else:
                        await workspace.aupload_bytes(path, after)
                await check_batch(batch, after=True)

            async def retire_shared(shared: SharedWorkspace, start: int, stop: int) -> bool:
                resources = shared.resources
                keys = [shared.system_rel(path) for path, _, _ in changes[start:stop]]
                (snapshot,) = await _complete_batch(
                    [asyncio.to_thread(resources.retirement_snapshot, keys)]
                )
                if snapshot is None:
                    return False
                for index in range(start, stop, 8):
                    await check_batch(changes[index : index + 8], after=False)
                await _complete_batch(
                    [asyncio.to_thread(resources.retire_shared_files, keys, snapshot)]
                )
                for index in range(start, stop, 8):
                    await check_batch(changes[index : index + 8], after=True)
                return True

            try:
                offset = 0
                while offset < len(changes):
                    # Coalesce only contiguous, deletion-only batches. Keep all file IO
                    # at eight paths; only the atomic overlay metadata write is shared.
                    stop = offset
                    if isinstance(workspace, SharedWorkspace):
                        while stop < min(len(changes), offset + 128) and all(
                            new is None for _, _, new in changes[stop : stop + 8]
                        ):
                            stop += 8
                        if stop > offset + 8 and await retire_shared(workspace, offset, stop):
                            offset = stop
                            continue
                    stop = max(offset + 8, stop)
                    for start in range(offset, stop, 8):
                        await _complete_batch([change_batch(changes[start : start + 8])])
                    offset = stop
                if not defer_commit:
                    await self._commit(workspace)
            except BaseException:
                await self._recover(workspace)
                raise
            return {
                "version": release.catalog.version,
                "changed_files": len(changes),
                "personal_copies": sorted(detached),
            }
