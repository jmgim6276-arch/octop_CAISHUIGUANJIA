"""Delay private desktop experts until their owner or an authorised task needs them."""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from contextvars import Context
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from octop.infra.errors import ErrorCode, OctopError

if TYPE_CHECKING:
    from octop.infra.agents.manager import AgentManager
    from octop.infra.db.repos.agents import AgentRow

logger = logging.getLogger(__name__)

# Gateway admission may be cancelled, rejected or dropped before an invocation.
_DISPATCH_GRACE_SECONDS = 6.0


@dataclass
class _Pending:
    owner: int
    init_workspace: bool
    done: asyncio.Event = field(default_factory=asyncio.Event)


class ClientExpertStartup:
    """One warm-up worker per registry, with priority for the expert being opened."""

    def __init__(self, manager: AgentManager) -> None:
        self._manager = manager
        self._pending: dict[str, _Pending] = {}
        self._active: set[int] = set()
        self._urgent: dict[str, None] = {}
        self._registering: _Pending | None = None
        self._worker: asyncio.Task[None] | None = None
        self._closed = False
        self._recovery_required = False
        self._first_turn: set[int] = set()
        self._queued: tuple[str, str] | None = None
        self._deadline: asyncio.TimerHandle | None = None

    def plan(self, rows: list[AgentRow]) -> None:
        manager = self._manager
        config = manager.octop_config
        if (
            not rows
            or config.company_auth_mode != "client"
            or not config.company_content_bundle_dir
        ):
            return

        from octop.infra.agents.teams import is_team_agent
        from octop.infra.content.catalog import parse_json
        from octop.infra.content.storage import store_path

        # The receipt is a scheduling hint only. Never register an ID from the file.
        # Unknown state falls back to the normal boot including workspace recovery.
        try:
            state = store_path(manager.paths.root / "company-content-client") / "state.json"
            if not state.is_file():
                return
            managed = {
                (int(uid), binding["agent_id"])
                for uid, info in parse_json(state.read_bytes())["users"].items()
                if info.get("version") and info.get("default_skills_seeded")
                for binding in info["experts"].values()
                if binding.get("installed") is True and not binding.get("personal_copy")
            }
        except (ValueError, TypeError, AttributeError, KeyError, OSError):
            logger.warning("Client expert startup metadata unavailable; using full startup")
            return

        repos = manager._repos
        jobs = {job.agent_id for job in repos.cron_repo.list_all(include_disabled=False)}
        channels = {
            channel.agent_id for channel in repos.channel_repo.list_all(include_disabled=False)
        }
        # Team members and connected peers may be needed before any local login.
        protected = {row.user_id for row in rows if is_team_agent(row)}
        protected.update(
            c.owner_user_id for c in repos.bridge_connection_repo.list_auto_reconnect()
        )
        for row in rows:
            if (
                row.user_id is not None
                and row.enabled
                and not row.is_shared
                and row.last_state != "stopped"
                and row.user_id not in protected
                and row.agent_id not in jobs
                and row.agent_id not in channels
                and (row.user_id, row.agent_id) in managed
            ):
                self._pending[row.agent_id] = _Pending(row.user_id, True)

    def defer_new(self, owner: int, agent_id: str) -> None:
        # ContentInstaller seeded this workspace. Preserve AgentManager.start's
        # init_workspace=False on first use; subsequent boots still repair it.
        self._pending[agent_id] = _Pending(owner, False)

    def pending(self, agent_id: str) -> bool:
        return agent_id in self._pending

    def activate(self, owner: int) -> None:
        if self._closed or not self._pending or owner in self._active:
            return
        if any(entry.owner == owner for entry in self._pending.values()):
            self._active.add(owner)
            self._schedule()

    async def ready(self, agent_id: str, *, owner: int | None = None) -> None:
        """Wait for the selected expert only. Trusted jobs need no desktop session."""
        entry = self._pending.get(agent_id)
        if (
            self._closed
            or entry is None
            or (owner is not None and (entry.owner != owner or owner not in self._active))
        ):
            return
        if not self._recovery_required:
            self._urgent[agent_id] = None
            self._schedule()
            await entry.done.wait()
        if self._recovery_required:
            raise OctopError.localized(ErrorCode.COMPANY_CONTENT_BUSY)

    async def wait_for_registration(self) -> None:
        """Let a new member reserve content between two background starts."""
        if self._registering is not None:
            await self._registering.done.wait()

    def recovery_required(self) -> None:
        """Wake callers without releasing the content reservation after a failed update."""
        self._recovery_required = True
        self._clear_dispatch()
        for entry in self._pending.values():
            entry.done.set()

    def queued(self, owner: int, agent_id: str, thread_id: str) -> None:
        """Give the first submitted dashboard turn time to reach the invocation guard."""
        if (
            self._closed
            or self._recovery_required
            or owner not in self._active
            or owner in self._first_turn
            or self._queued is not None
            or not any(item.owner == owner for item in self._pending.values())
        ):
            return
        # Repeated turns and switching threads cannot extend the bounded pause.
        self._first_turn.add(owner)
        self._queued = agent_id, thread_id
        self._deadline = asyncio.get_running_loop().call_later(
            _DISPATCH_GRACE_SECONDS, self._clear_dispatch, context=Context()
        )

    def dispatched(self, agent_id: str, *, cancelled_thread: str | None = None) -> None:
        """The invocation guard now owns the priority, or the user cancelled the turn."""
        if (
            self._queued
            and self._queued[0] == agent_id
            and (cancelled_thread is None or self._queued[1] == cancelled_thread)
        ):
            self._clear_dispatch()

    def _clear_dispatch(self) -> None:
        if self._deadline is not None:
            self._deadline.cancel()
            self._deadline = None
            self._queued = None
            self.resume()

    def resume(self) -> None:
        """Content updates and foreground calls have priority over speculative starts."""
        if self._active or self._urgent:
            self._schedule()

    def _schedule(self) -> None:
        if (
            self._closed
            or self._recovery_required
            or self._manager._content_update_hold is not None
        ):
            return
        if not self._urgent and (self._queued or self._manager._active_invocations):
            return
        if self._worker is None or self._worker.done():
            # Never capture the requesting user's ContextVars in another user's runtime.
            self._worker = asyncio.create_task(
                self._drain(), name="client-expert-startup", context=Context()
            )

    async def _drain(self) -> None:
        manager = self._manager
        while not self._closed:
            async with manager._lock:
                if self._closed or manager._content_update_hold is not None:
                    return
                if not self._urgent and (self._queued or manager._active_invocations):
                    return
                agent_id = next(iter(self._urgent), None) or next(
                    (aid for aid, item in self._pending.items() if item.owner in self._active),
                    None,
                )
                if agent_id is None:
                    self._active.clear()
                    self._first_turn.clear()
                    return
                item = self._pending[agent_id]
                self._registering = item
                try:
                    # Recheck after any delete, stop, owner or content change during login.
                    row = manager.get_row(agent_id)
                    if (
                        row is not None
                        and row.user_id == item.owner
                        and row.enabled
                        and row.last_state == "starting"
                    ):
                        await manager._boot_one(row, init_workspace=item.init_workspace)
                except Exception:
                    logger.exception("Failed to restore client expert %s", agent_id)
                finally:
                    self._urgent.pop(agent_id, None)
                    self._pending.pop(agent_id, None)
                    self._registering = None
                    item.done.set()
            # Give waiting logins first chance to reserve the content-update hold.
            await asyncio.sleep(0)

    async def shutdown(self) -> None:
        self._closed = True
        self._clear_dispatch()
        # Draining the current registration avoids closing a live SQLite worker.
        if self._worker is not None:
            with suppress(asyncio.CancelledError):
                await self._worker
        for item in self._pending.values():
            item.done.set()
        self._pending.clear()


def startup_for(manager: Any) -> ClientExpertStartup | None:
    startup = getattr(manager, "client_startup", None)
    return startup if isinstance(startup, ClientExpertStartup) else None


def for_server(server: Any) -> ClientExpertStartup | None:
    return startup_for(getattr(getattr(server, "app_runtime", None), "agent_registry", None))
