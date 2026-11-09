"""Coordinate package activation and expert workspaces with a durable commit decision.

No customer row is matched by display name. Existing expert overrides, chats, personal
files, and removed templates survive. A failed prepare rolls back; after the durable
decision recovery finishes that same verified version before tasks are admitted.
"""

from __future__ import annotations

import asyncio
import copy
from typing import TYPE_CHECKING, Any

from octop.infra.agents.manager import AgentCreateSpec
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.ulid import new_short_id

from .catalog import ContentError, parse_json
from .packages import OfficialPackages
from .release import VerifiedRelease, version_tuple
from .storage import atomic_json, content_lock, store_path
from .workspace_update import WorkspaceContent

if TYPE_CHECKING:
    from octop.infra.agents.manager import AgentManager


class ContentInstaller:
    def __init__(self, services: SharedServices, manager: AgentManager) -> None:
        self.services = services
        self.manager = manager
        self.root = store_path(services.paths.root / "company-content-client")
        self.packages = OfficialPackages(services.paths.skill_packages_dir)

    def state(self) -> dict[str, Any]:
        path = self.root / "state.json"
        return parse_json(path.read_bytes()) if path.exists() else {"users": {}}

    def workspace_content(self, agent_id: str) -> WorkspaceContent:
        # Agent IDs originate exclusively from the registry, never a manifest path.
        return WorkspaceContent(self.root / "workspaces" / agent_id)

    async def _settle(self, journal: dict[str, Any], *, reload: bool) -> None:
        commit = journal["phase"] == "commit"
        for entry in journal["entries"]:
            agent_id = entry["agent_id"]
            workspace = self.manager.workspace_for_agent(agent_id)
            if workspace is None:
                if commit:
                    raise ContentError("prepared expert is missing during content recovery")
                continue
            content = self.workspace_content(agent_id)
            if commit:
                await content.commit(workspace)
            else:
                await content.recover(workspace)
            if entry["new"]:
                self.services.agent_repo.set_enabled(agent_id, commit)
                if commit:
                    self.services.agent_repo.set_state(agent_id, "starting")
        if commit:
            await asyncio.to_thread(self.packages.activate, journal["version"])
            await asyncio.to_thread(atomic_json, self.root / "state.json", journal["next_state"])
        else:
            # Retain disabled prepared rows for a safe retry, without deleting any workspace.
            await asyncio.to_thread(
                atomic_json, self.root / "state.json", journal["rollback_state"]
            )
        if reload:
            new_ids = {e["agent_id"] for e in journal["entries"] if e["new"]}
            # Other agents may also attach an official package. Refresh their projection
            # under the same reservation, while respecting deliberately stopped agents.
            for row in self.manager.list_rows():
                if row.enabled and row.last_state != "stopped":
                    if row.agent_id in new_ids:
                        await self.manager.start(row.agent_id)
                    else:
                        await self.manager.reload(row.agent_id)
        await asyncio.to_thread((self.root / "pending.json").unlink)

    async def recover_before_boot(self) -> None:
        """Called before harness boot so half-installed files cannot enter a conversation."""
        path = self.root / "pending.json"
        if path.exists():
            with content_lock(self.root):
                await self._settle(
                    parse_json(await asyncio.to_thread(path.read_bytes)), reload=False
                )

    async def apply(self, release: VerifiedRelease, user_id: int) -> dict[str, Any]:
        if not self.manager.try_begin_content_update():
            raise OctopError(ErrorCode.COMPANY_CONTENT_BUSY, "content update requires an idle host")
        settled = False
        try:
            with content_lock(self.root):
                pending = self.root / "pending.json"
                if pending.exists():
                    await self._settle(
                        parse_json(await asyncio.to_thread(pending.read_bytes)), reload=True
                    )
                active = await asyncio.to_thread(self.packages.version)
                if active and version_tuple(release.catalog.version) < version_tuple(active):
                    raise ContentError("automatic content downgrade refused")
                await asyncio.to_thread(self.packages.prepare, release)
                original = await asyncio.to_thread(self.state)
                next_state = copy.deepcopy(original)
                user = next_state["users"].setdefault(
                    str(user_id), {"version": None, "experts": {}}
                )
                entries = []
                names = {r.name for r in self.manager.list_agents(user_id)}
                for expert in release.catalog.experts:
                    binding = user["experts"].get(expert.id)
                    if (
                        binding
                        and binding["installed"]
                        and not self.manager.get_row(binding["agent_id"])
                    ):
                        # A customer deliberately removed this expert; do not resurrect it.
                        continue
                    if binding is None:
                        agent_id = new_short_id()
                        while self.manager.get_row(agent_id):
                            agent_id = new_short_id()
                        binding = {"agent_id": agent_id, "installed": False}
                        user["experts"][expert.id] = binding
                    row = self.manager.get_row(binding["agent_id"])
                    if row and row.user_id != user_id:
                        raise ContentError("managed expert ownership changed")
                    name = expert.name
                    suffix = 1
                    while name in names:
                        suffix += 1
                        name = f"{expert.name} · {suffix}"
                    names.add(name)
                    entries.append(
                        {
                            "agent_id": binding["agent_id"],
                            "expert_id": expert.id,
                            "new": not binding["installed"],
                            "name": name,
                        }
                    )
                rollback_state = copy.deepcopy(next_state)
                for entry in entries:
                    user["experts"][entry["expert_id"]]["installed"] = True
                user["version"] = release.catalog.version
                journal = {
                    "phase": "prepare",
                    "version": release.catalog.version,
                    "entries": entries,
                    "next_state": next_state,
                    "rollback_state": rollback_state,
                }
                await asyncio.to_thread(atomic_json, pending, journal)
                results = []
                try:
                    for entry in entries:
                        agent_id, expert_id = entry["agent_id"], entry["expert_id"]
                        row = self.manager.get_row(agent_id)
                        if row is None:
                            expert = next(e for e in release.catalog.experts if e.id == expert_id)

                            async def initialize(
                                row: Any, workspace: Any, template_id: str = expert_id
                            ) -> None:
                                results.append(
                                    await self.workspace_content(row.agent_id).apply(
                                        workspace, release, template_id, defer_commit=True
                                    )
                                )
                                self.services.agent_repo.set_enabled(row.agent_id, False)

                            await self.manager.create(
                                AgentCreateSpec(
                                    agent_id=agent_id,
                                    user_id=user_id,
                                    name=entry["name"],
                                    description=expert.description,
                                    icon_name=expert.icon_name,
                                    color=expert.color,
                                ),
                                workspace_initializer=initialize,
                                activate_runtime=False,
                            )
                        else:
                            workspace = self.manager.workspace_for_agent(agent_id)
                            if workspace is None:
                                raise ContentError("managed expert workspace is unavailable")
                            results.append(
                                await self.workspace_content(agent_id).apply(
                                    workspace, release, expert_id, defer_commit=True
                                )
                            )
                    journal["phase"] = "commit"
                    await asyncio.to_thread(atomic_json, pending, journal)
                except BaseException:
                    # Recover according to the durable decision, including an interrupted
                    # metadata write whose outcome the caller cannot infer from an exception.
                    persisted = parse_json(await asyncio.to_thread(pending.read_bytes))
                    await self._settle(persisted, reload=True)
                    settled = True
                    raise
                await self._settle(journal, reload=True)
                settled = True
                return {
                    "version": release.catalog.version,
                    "experts": len(entries),
                    "personal_copies": sum(len(r["personal_copies"]) for r in results),
                }
        finally:
            # A failed recovery stays closed until restart/recovery; admitting tasks could
            # expose a mixture of versions. Ordinary preflight failures release immediately.
            if settled or not (self.root / "pending.json").exists():
                self.manager.end_content_update()
