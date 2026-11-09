"""Recoverable company-content updates through BackendWorkspace only.

The application caller must reserve the expert against new tasks and editor writes for
the whole operation, and reload it after success. This module never touches its model,
name, account, chat history or customer files.
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any

from octop_harness.backends.workspace import BackendWorkspace

from .catalog import ContentError, sha256
from .release import VerifiedRelease, version_tuple
from .storage import atomic_bytes, atomic_json, content_lock, store_path


def expert_groups(release: VerifiedRelease, expert_id: str) -> dict[str, dict[str, bytes]]:
    catalog = release.catalog
    expert = next((e for e in catalog.experts if e.id == expert_id), None)
    if expert is None:
        raise ContentError("expert template not in release")
    selected = set(expert.skills)
    for package in catalog.packages:
        if package.id in expert.packages:
            selected.update(package.skills)
    groups = {"expert": {a.target: release.files[a.source] for a in expert.assets}}
    for skill in catalog.skills:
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
        for entry in journal["entries"]:
            if digest_optional(await workspace.adownload_bytes(entry["path"])) != entry["after"]:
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
        expert_id: str,
        *,
        allow_downgrade: bool = False,
        defer_commit: bool = False,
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
            incoming = await asyncio.to_thread(expert_groups, release, expert_id)
            detached = set(previous["detached"])
            ownership = dict(previous["groups"])
            changes: list[tuple[str, bytes | None, bytes | None]] = []
            for group in sorted(incoming.keys() | ownership.keys()):
                if group in detached:
                    continue
                baseline = ownership.get(group, {})
                target = incoming.get(group, {})
                current = {
                    path: await workspace.adownload_bytes(path)
                    for path in sorted(baseline.keys() | target.keys())
                }
                if any(
                    digest_optional(data) != baseline.get(path) and data != target.get(path)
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
            transaction = uuid.uuid4().hex
            entries = []
            for path, before, after in changes:
                before_hash = digest_optional(before)
                if before is not None:
                    await asyncio.to_thread(
                        atomic_bytes, self.root / "backups" / transaction / str(before_hash), before
                    )
                entries.append(
                    {"path": path, "before": before_hash, "after": digest_optional(after)}
                )
            state = {
                "version": release.catalog.version,
                "expert_id": expert_id,
                "groups": ownership,
                "detached": sorted(detached),
                "transaction": transaction,
            }
            await asyncio.to_thread(
                atomic_json,
                self.root / "pending.json",
                {"id": transaction, "entries": entries, "state": state},
            )
            try:
                for path, before, after in changes:
                    if await workspace.adownload_bytes(path) != before:
                        raise ContentError("workspace changed while updating")
                    if after is None:
                        await workspace.adelete(path)
                    else:
                        await workspace.aupload_bytes(path, after)
                    if await workspace.adownload_bytes(path) != after:
                        raise ContentError("workspace content write failed")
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
