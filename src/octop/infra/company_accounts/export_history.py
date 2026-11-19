"""Read owned conversations from persistent stores without an agent runtime."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from octop.infra.agents.memory.backend import open_memory_kwargs
from octop.infra.agents.memory.thread_cleanup import agent_config_from_row, workspace_for_agent_row
from octop.infra.agents.workspace.dir import host_system_dir
from octop.infra.db.repos.personal_export import PersonalExportRepo
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.history.reader import export_messages
from octop.infra.history.service import HistoryArchive
from octop.infra.history.stored_checkpoint import (
    postgres_checkpoint_snapshot,
    sqlite_checkpoint_snapshot,
)


class PersonalHistoryReader:
    def __init__(self, services: SharedServices, archive: HistoryArchive, user_id: int) -> None:
        self.services = services
        self.archive = archive
        self.user_id = user_id
        self.repo = PersonalExportRepo(services.db)

    def require_owner(self, agent_id: str, thread_id: str) -> None:
        if not self.repo.owns_thread(self.user_id, thread_id, agent_id):
            raise OctopError(ErrorCode.FORBIDDEN, "personal conversation required")

    def checkpoint(
        self, agent_id: str, thread_id: str, anchor: dict[str, Any] | None
    ) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        self.require_owner(agent_id, thread_id)
        row = self.services.agent_repo.get(agent_id)
        if row is None:
            raise OctopError(ErrorCode.NOT_FOUND, "conversation expert missing")
        cfg = agent_config_from_row(row)
        workspace = workspace_for_agent_row(row, paths=self.services.paths)
        memory = cfg.get("memory") or {}
        if memory.get("memory_enabled") is False:
            return sqlite_checkpoint_snapshot(
                host_system_dir(workspace, cfg) / "checkpoints.sqlite", thread_id, anchor
            )
        _, backend, options = open_memory_kwargs(
            agent_id=agent_id, cfg=cfg, octop_config=self.services.config, workspace_dir=workspace
        )
        assert options is not None
        if backend == "postgres":
            return postgres_checkpoint_snapshot(options["dsn"], thread_id, anchor)
        return sqlite_checkpoint_snapshot(Path(options["db_path"]), thread_id, anchor)

    async def read(self, agent_id: str, thread_id: str) -> list[Any]:
        self.require_owner(agent_id, thread_id)

        async def stored(
            aid: str, tid: str, anchor: dict[str, Any] | None
        ) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
            return await asyncio.to_thread(self.checkpoint, aid, tid, anchor)

        messages = await export_messages(
            self.archive, None, agent_id, thread_id, checkpoint_reader=stored
        )
        self.require_owner(agent_id, thread_id)
        return messages
