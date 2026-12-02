"""Export confirmed-private cloud workspaces without reading host fallback files."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any

from octop_harness.backends.cloud_storage_base import CloudStorageBackend
from octop_harness.backends.workspace import remote_workspace_virtual_root

from octop.infra.agents.memory.thread_cleanup import workspace_for_agent_row
from octop.infra.company_accounts.export_files import _EXCLUDED
from octop.infra.db.repos.personal_export import PersonalExportRepo
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError


def private_cloud_workspace_files(
    services: SharedServices,
    user_id: int,
    resolve_workspace: Callable[[str], Any],
    unavailable: list[dict[str, str]],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    repo = PersonalExportRepo(services.db)
    forbidden_roots = [
        PurePosixPath(
            remote_workspace_virtual_root(workspace_for_agent_row(row, paths=services.paths))
        )
        for row in services.agent_repo.list_all()
        if not repo.private_workspace_owner(user_id, row.agent_id)
    ]
    entries: list[dict[str, Any]] = []
    remaining = []
    for workspace_index, issue in enumerate(unavailable):
        if issue["reason"] != "remote_workspace_requires_backend_export":
            remaining.append(issue)
            continue
        aid = issue["agent_id"]
        if not repo.private_workspace_owner(user_id, aid):
            raise OctopError(ErrorCode.FORBIDDEN, "workspace ownership changed")
        workspace = resolve_workspace(aid)
        if workspace is None or not isinstance(workspace.backend, CloudStorageBackend):
            remaining.append(issue)
            continue
        root = PurePosixPath(remote_workspace_virtual_root(workspace.workspace_dir))
        if any(
            root.is_relative_to(other) or other.is_relative_to(root) for other in forbidden_roots
        ):
            remaining.append({"agent_id": aid, "reason": "remote_workspace_overlaps_another_owner"})
            continue
        prefix = workspace.system_files_path.strip("/").casefold()
        pending, visited = [root], set()
        while pending:
            folder = pending.pop()
            if folder in visited:
                continue
            visited.add(folder)
            listing = workspace.backend.ls(str(folder))
            if listing.error:
                raise OSError("remote workspace listing failed")
            for item in listing.entries or []:
                raw = str(item["path"])
                path = PurePosixPath(raw)
                if ".." in path.parts or "\\" in raw or not path.is_relative_to(root):
                    raise OctopError(ErrorCode.FORBIDDEN, "remote listing escaped workspace")
                relative = path.relative_to(root).as_posix()
                parts = path.relative_to(root).parts
                if not parts or any(p.casefold() in _EXCLUDED for p in parts):
                    continue
                lowered = relative.casefold()
                if (prefix and (lowered == prefix or lowered.startswith(prefix + "/"))) or any(
                    p.casefold().startswith((".env.", "memory.sqlite-", "checkpoints.sqlite-"))
                    for p in parts
                ):
                    continue
                if item.get("is_dir"):
                    pending.append(path)
                else:
                    entries.append(
                        {
                            "agent_id": aid,
                            "remote_backend": workspace.backend,
                            "remote_path": str(path),
                            "archive_path": f"cloud-workspaces/{workspace_index + 1:06d}/{relative}",
                        }
                    )
    return entries, remaining


def write_cloud_workspace_file(
    archive: Any, entry: dict[str, Any], repo: PersonalExportRepo, user_id: int
) -> None:
    if not repo.private_workspace_owner(user_id, entry["agent_id"]):
        raise OctopError(ErrorCode.FORBIDDEN, "workspace ownership changed")
    responses = entry["remote_backend"].download_files([entry["remote_path"]])
    if (
        len(responses) != 1
        or responses[0].error
        or responses[0].content is None
        or responses[0].path != entry["remote_path"]
    ):
        raise OSError("remote workspace file unavailable")
    if not repo.private_workspace_owner(user_id, entry["agent_id"]):
        raise OctopError(ErrorCode.FORBIDDEN, "workspace ownership changed")
    archive.writestr(entry["archive_path"], responses[0].content)
