"""Local private workspace inventory. Shared files need separate provenance."""

from __future__ import annotations

import hashlib
import os
import shutil
import zipfile
from pathlib import Path
from typing import Any

from octop.infra.agents.memory.thread_cleanup import agent_config_from_row, workspace_for_agent_row
from octop.infra.agents.workspace.dir import system_files_path_from_config
from octop.infra.db.repos.personal_export import PersonalExportRepo
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError

_EXCLUDED = frozenset(
    {
        ".kxcz",
        ".octop",
        ".kxcz-auth",
        ".octop-auth",
        ".env",
        ".git",
        ".venv",
        "node_modules",
        "__pycache__",
        "_builtin_skills",
        "memory.sqlite",
        "checkpoints.sqlite",
    }
)


def _linked(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def write_private_workspace_file(
    archive: zipfile.ZipFile, entry: dict[str, Any], repo: PersonalExportRepo, user_id: int
) -> None:
    if "remote_backend" in entry:
        from octop.infra.company_accounts.export_remote import write_cloud_workspace_file

        write_cloud_workspace_file(archive, entry, repo, user_id)
        return
    source, root = entry["source"], entry["root"]

    def verify() -> None:
        owned = (
            repo.owns_business_blob(user_id, entry["item_id"], entry["blob"])
            if "item_id" in entry
            else repo.private_workspace_owner(user_id, entry["agent_id"])
        )
        if not owned:
            raise OctopError(ErrorCode.FORBIDDEN, "workspace ownership changed")
        if not source.resolve().is_relative_to(root) or any(
            _linked(p) for p in (source, *source.parents)
        ):
            raise OctopError(ErrorCode.FORBIDDEN, "workspace file path changed")

    verify()
    before = source.stat()
    if before.st_nlink > 1:
        raise OctopError(ErrorCode.FORBIDDEN, "linked workspace file requires explicit export")
    with source.open("rb") as incoming:
        opened = os.fstat(incoming.fileno())
        if (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino):
            raise OctopError(ErrorCode.FORBIDDEN, "workspace file changed during export")
        with archive.open(entry["archive_path"], "w", force_zip64=True) as outgoing:
            if "sha256" in entry:
                digest = hashlib.sha256()
                while block := incoming.read(1024 * 1024):
                    digest.update(block)
                    outgoing.write(block)
                if digest.hexdigest() != entry["sha256"]:
                    raise ValueError("business archive file checksum mismatch")
            else:
                shutil.copyfileobj(incoming, outgoing)
        after = os.fstat(incoming.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError("workspace file changed during export; retry when idle")
    verify()


def private_business_archive_files(services: SharedServices, user_id: int) -> list[dict[str, Any]]:
    from octop.infra.db.repos.customers import CustomerRepo

    root = (services.paths.customers_dir / str(user_id)).resolve()
    files = []
    for index, item in enumerate(CustomerRepo(services.db).list_records("items", user_id)):
        blob = item.get("blob")
        if not blob:
            continue
        # Generated snapshots are content-addressed under the numeric owner ID.
        # Never trust payload paths to identify ownership or follow other roots.
        source = services.paths.customers_dir / str(blob)
        if not source.resolve().is_relative_to(root):
            raise OctopError(ErrorCode.FORBIDDEN, "business archive path outside owner root")
        files.append(
            {
                "item_id": item["id"],
                "blob": blob,
                "sha256": item.get("sha256"),
                "source": source,
                "root": root,
                "archive_path": f"business-files/{index + 1:06d}{source.suffix}",
            }
        )
    return files


def private_local_workspace_files(
    services: SharedServices, user_id: int
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    repo = PersonalExportRepo(services.db)
    files: list[dict[str, Any]] = []
    unavailable: list[dict[str, str]] = []
    other_roots = [
        workspace_for_agent_row(row, paths=services.paths).resolve()
        for row in services.agent_repo.list_all()
        if row.user_id != user_id
    ]
    for index, row in enumerate(services.agent_repo.list_by_user(user_id)):
        if not repo.private_workspace_owner(user_id, row.agent_id):
            unavailable.append(
                {"agent_id": row.agent_id, "reason": "shared_workspace_requires_file_provenance"}
            )
            continue
        cfg = agent_config_from_row(row)
        backend = cfg.get("backend") or {}
        if backend.get("type", "local_shell") not in {"filesystem", "local_shell"}:
            unavailable.append(
                {"agent_id": row.agent_id, "reason": "remote_workspace_requires_backend_export"}
            )
            continue
        root = workspace_for_agent_row(row, paths=services.paths)
        if not root.exists():
            unavailable.append({"agent_id": row.agent_id, "reason": "workspace_missing"})
            continue
        if any(_linked(p) for p in (root, *root.parents)):
            unavailable.append({"agent_id": row.agent_id, "reason": "workspace_link_not_followed"})
            continue
        root = root.resolve()
        if any(
            root == other or root.is_relative_to(other) or other.is_relative_to(root)
            for other in other_roots
        ):
            unavailable.append(
                {"agent_id": row.agent_id, "reason": "workspace_overlaps_another_owner"}
            )
            continue
        system_prefix = system_files_path_from_config(cfg).replace("\\", "/").strip("/").casefold()

        def fail_walk(error: OSError) -> None:
            raise error

        for directory, dirs, names in os.walk(root, followlinks=False, onerror=fail_walk):
            parent = Path(directory)
            for name in dirs + names:
                if _linked(parent / name):
                    unavailable.append(
                        {
                            "agent_id": row.agent_id,
                            "reason": "linked_path_not_followed",
                            "path": (parent / name).relative_to(root).as_posix(),
                        }
                    )
            dirs[:] = [
                name
                for name in dirs
                if name.casefold() not in _EXCLUDED
                and not _linked(parent / name)
                and (parent / name).relative_to(root).as_posix().casefold() != system_prefix
            ]
            for name in sorted(names):
                source = parent / name
                if (
                    name.casefold() in _EXCLUDED
                    or name.casefold().startswith(
                        (".env.", "memory.sqlite-", "checkpoints.sqlite-")
                    )
                    or _linked(source)
                    or not source.is_file()
                ):
                    continue
                relative = source.relative_to(root).as_posix()
                files.append(
                    {
                        "agent_id": row.agent_id,
                        "source": source,
                        "root": root,
                        "archive_path": f"workspaces/{index + 1:06d}/{relative}",
                    }
                )
        if not repo.private_workspace_owner(user_id, row.agent_id):
            raise OctopError(ErrorCode.FORBIDDEN, "workspace ownership changed")
    return files, unavailable
