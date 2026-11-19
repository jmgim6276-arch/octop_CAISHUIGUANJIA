"""Personal export assembly, independent of model invocation and company roles."""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import uuid
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from octop.infra.db.repos.personal_export import PersonalExportRepo
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.history.service import HistoryArchive
from octop.infra.utils.user_downloads import downloads_dir

HistoryReader = Callable[[str, str], Awaitable[list[Any]]]


@dataclass
class PreparedPersonalExport:
    path: Path
    temporary: tempfile.TemporaryDirectory[str]

    def cleanup(self) -> None:
        self.temporary.cleanup()

    async def save_download_safely(self) -> Path:
        copying = asyncio.create_task(asyncio.to_thread(self.save_download))
        try:
            return await asyncio.shield(copying)
        except asyncio.CancelledError:
            # Keep the source ZIP alive until the worker has closed it. Repeated
            # cancellation must not race the caller's temporary-directory cleanup.
            while not copying.done():
                try:
                    await asyncio.shield(copying)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            if not copying.cancelled() and copying.exception() is None:
                copying.result().unlink(missing_ok=True)
            raise

    def save_download(self) -> Path:
        destination = downloads_dir() / f"kxcz-personal-records-{uuid.uuid4().hex[:12]}.zip"
        with destination.open("xb") as output:
            try:
                with self.path.open("rb") as source:
                    shutil.copyfileobj(source, output)
            except BaseException:
                output.close()
                destination.unlink(missing_ok=True)
                raise
        return destination


async def prepare_personal_export(
    services: SharedServices,
    archive: HistoryArchive,
    user_id: int,
    *,
    resolve_workspace: Callable[[str], Any] | None = None,
) -> PreparedPersonalExport:
    from octop.infra.company_accounts.export_files import (
        private_business_archive_files,
        private_local_workspace_files,
    )
    from octop.infra.company_accounts.export_history import PersonalHistoryReader

    temporary = tempfile.TemporaryDirectory(prefix="kxcz-personal-export-")
    try:
        reader = PersonalHistoryReader(services, archive, user_id)
        workspace_files, unavailable = await asyncio.to_thread(
            private_local_workspace_files, services, user_id
        )
        if resolve_workspace is not None:
            from octop.infra.company_accounts.export_remote import private_cloud_workspace_files

            cloud_files, unavailable = await asyncio.to_thread(
                private_cloud_workspace_files, services, user_id, resolve_workspace, unavailable
            )
            workspace_files.extend(cloud_files)
        path = await export_personal_records(
            PersonalExportRepo(services.db),
            user_id,
            reader.read,
            output_dir=Path(temporary.name),
            workspace_files=workspace_files,
            unavailable_workspaces=unavailable,
            business_files=await asyncio.to_thread(
                private_business_archive_files, services, user_id
            ),
        )
        return PreparedPersonalExport(path, temporary)
    except BaseException:
        temporary.cleanup()
        raise


async def export_personal_records(
    repo: PersonalExportRepo,
    user_id: int,
    read_history: HistoryReader,
    *,
    output_dir: Path,
    workspace_files: list[dict[str, Any]] | None = None,
    unavailable_workspaces: list[dict[str, str]] | None = None,
    business_files: list[dict[str, Any]] | None = None,
) -> Path:
    """Build identity/chat records and eligible private local workspace files.

    A failed or inaccessible history aborts the export. Never silently label an
    incomplete projection as the user's complete conversation history.
    """
    inventory = await asyncio.to_thread(repo.inventory, user_id)
    if inventory is None:
        raise OctopError(ErrorCode.FORBIDDEN, "active personal identity required")
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        prefix="personal-", suffix=".zip", dir=output_dir, delete=False
    ) as temporary:
        destination = Path(temporary.name)
    try:
        with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                "profile.json", json.dumps(inventory["profile"], ensure_ascii=False, indent=2)
            )
            archive.writestr(
                "agents.json", json.dumps(inventory["agents"], ensure_ascii=False, indent=2)
            )
            archive.writestr(
                "business-records.json",
                json.dumps(inventory["business_records"], ensure_ascii=False, indent=2),
            )
            for index, thread in enumerate(inventory["threads"]):
                if not await asyncio.to_thread(
                    repo.owns_thread, user_id, thread["thread_id"], thread["agent_id"]
                ):
                    raise OctopError(ErrorCode.FORBIDDEN, "conversation ownership changed")
                messages = await read_history(thread["agent_id"], thread["thread_id"])
                # Recheck after awaited storage reads so a concurrent change cannot
                # turn a stale snapshot into a cross-user archive.
                if not await asyncio.to_thread(
                    repo.owns_thread, user_id, thread["thread_id"], thread["agent_id"]
                ):
                    raise OctopError(ErrorCode.FORBIDDEN, "conversation ownership changed")
                archive.writestr(
                    f"conversations/{index + 1:06d}.json",
                    json.dumps({**thread, "messages": messages}, ensure_ascii=False, indent=2),
                )
            from octop.infra.company_accounts.export_files import write_private_workspace_file

            for entry in [*(workspace_files or []), *(business_files or [])]:
                copying = asyncio.create_task(
                    asyncio.to_thread(write_private_workspace_file, archive, entry, repo, user_id)
                )
                try:
                    await asyncio.shield(copying)
                except asyncio.CancelledError:
                    # A worker thread cannot be cancelled. Finish its current write
                    # before closing/removing the ZIP, then propagate cancellation.
                    while not copying.done():
                        try:
                            await asyncio.shield(copying)
                        except asyncio.CancelledError:
                            continue
                        except Exception:
                            break
                    if not copying.cancelled():
                        copying.exception()
                    raise
            archive.writestr(
                "manifest.json",
                json.dumps(
                    {
                        "format": "kxcz-personal-records-v1",
                        "scope": [
                            "profile",
                            "owned-agent-metadata",
                            "owned-conversations",
                            "owned-business-records",
                        ]
                        + (["private-workspaces"] if workspace_files is not None else []),
                        "workspace_files_included": workspace_files is not None,
                        "workspace_file_count": len(workspace_files or []),
                        "business_files": [
                            {"item_id": e["item_id"], "path": e["archive_path"]}
                            for e in business_files or []
                        ],
                        "business_files_included": business_files is not None,
                        "workspace_files": [
                            {"agent_id": e["agent_id"], "path": e["archive_path"]}
                            for e in workspace_files or []
                        ],
                        "unavailable_workspaces": unavailable_workspaces or [],
                        "conversation_count": len(inventory["threads"]),
                        "attachment_references_included": True,
                        "attachment_reference_count": sum(
                            len(thread["artifacts"]) for thread in inventory["threads"]
                        ),
                        "attachment_content_policy": (
                            "References belong to the exported conversations. File bytes are included "
                            "only when listed in workspace_files or business_files; a reference alone does not prove "
                            "a shared or remote file was exported."
                        ),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
            )
        if await asyncio.to_thread(repo.inventory, user_id) is None:
            raise OctopError(ErrorCode.FORBIDDEN, "identity disabled during export")
        return destination
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
