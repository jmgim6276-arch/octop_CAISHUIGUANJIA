"""Coordinate package activation and expert workspaces with a durable commit decision.

No customer row is matched by display name. Existing expert overrides, chats, personal
files, and removed templates survive. A failed prepare rolls back; after the durable
decision recovery finishes that same verified version before tasks are admitted.
"""

from __future__ import annotations

import asyncio
import copy
from pathlib import Path
from typing import TYPE_CHECKING, Any

from octop.infra.agents.experts.catalog import read_workspace_manifest_data
from octop.infra.agents.manager import AgentCreateSpec, skill_package_ids_list
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.ulid import new_short_id

from .catalog import ContentError, parse_json
from .packages import OfficialPackages, package_id
from .release import VerifiedRelease, version_tuple
from .storage import atomic_json, atomic_new_tree, content_lock, store_path
from .workspace_update import WorkspaceContent

if TYPE_CHECKING:
    from octop.infra.agents.manager import AgentManager


class ContentInstaller:
    def __init__(self, services: SharedServices, manager: AgentManager) -> None:
        self.services = services
        self.manager = manager
        self.root = store_path(services.paths.root / "company-content-client")
        bundle = services.config.company_content_bundle_dir
        bundle_path = Path(bundle) if bundle else None
        if bundle_path is not None and not bundle_path.is_absolute():
            bundle_path = services.paths.root / bundle_path
        self.public_root = bundle_path.parent / "public-content" if bundle_path else None
        public_versions = (
            self.public_root / "packages" / ".company-content" / "versions"
            if self.public_root
            else None
        )
        self.packages = OfficialPackages(services.paths.skill_packages_dir, public_versions)

    def state(self) -> dict[str, Any]:
        path = self.root / "state.json"
        return parse_json(path.read_bytes()) if path.exists() else {"users": {}}

    def workspace_content(self, agent_id: str) -> WorkspaceContent:
        # Agent IDs originate exclusively from the registry, never a manifest path.
        return WorkspaceContent(self.root / "workspaces" / agent_id)

    def shared_source(self, release: VerifiedRelease) -> Path:
        recovered = self.root / "cache" / "recovered" / release.catalog.version / "source"
        if recovered.is_dir():
            return recovered
        if self.public_root:
            public = self.public_root / "cache" / "releases" / release.catalog.version / "source"
            if public.is_dir():
                return public
        cached = self.root / "cache" / "releases" / release.catalog.version / "source"
        if cached.is_dir():
            return cached
        root = self.root / "resources" / release.catalog.version
        if not root.exists():
            atomic_new_tree(root, release.files)
        return root

    async def existing_templates(self, user_id: int) -> dict[str, list[str]]:
        """An explicit persisted template ID can identify a renamed legacy expert."""
        matches: dict[str, list[str]] = {}
        for row in self.manager.list_agents(user_id):
            workspace = self.manager.workspace_for_agent(row.agent_id)
            if workspace is not None:
                manifest = await read_workspace_manifest_data(workspace)
                identifier = manifest.get("id") if manifest else None
                if isinstance(identifier, str):
                    matches.setdefault(identifier, []).append(row.agent_id)
        return matches

    async def installed_skills(
        self, agent_id: str, release: VerifiedRelease, expert_id: str | None = None
    ) -> set[str]:
        workspace = self.manager.workspace_for_agent(agent_id)
        if workspace is None:
            return set()
        content = self.workspace_content(agent_id)
        previous = await asyncio.to_thread(content.state)
        owned = {
            group.removeprefix("skill:")
            for group in previous["groups"] | dict.fromkeys(previous["detached"])
            if group.startswith("skill:")
        }
        selected = set(previous.get("extra_skills", [])) if expert_id else owned
        declared: set[str] = set()
        if expert_id:
            expert = next(e for e in release.catalog.experts if e.id == expert_id)
            declared.update(expert.skills)
            for package in release.catalog.packages:
                if package.id in expert.packages:
                    declared.update(package.skills)
        for skill in release.catalog.skills:
            if expert_id and (skill.id in declared or skill.id in owned):
                continue
            if await workspace.adownload_bytes(f"skills/{skill.runtime_slug}/SKILL.md") is not None:
                selected.add(skill.id)
        return selected

    def _restore_linked_skills(
        self,
        agent_id: str,
        release: VerifiedRelease,
        baseline: VerifiedRelease | None,
        *,
        retain_all: bool = False,
        expert_id: str | None = None,
        skill_ids: set[str] | None = None,
    ) -> set[str]:
        """Materialize disappearing package skills before changing the shared projection."""
        if baseline is None or self.manager.get_row(agent_id) is None:
            return set()
        attached = set(skill_package_ids_list(self.manager.get_config(agent_id)))
        offered = {skill.id for skill in release.catalog.skills}
        available = (skill_ids or set()) & offered
        expert = next((item for item in release.catalog.experts if item.id == expert_id), None)
        if expert:
            available.update(expert.skills)
        for package in release.catalog.packages:
            if package_id(package.id) in attached or (expert and package.id in expert.packages):
                available.update(package.skills)
        return {
            identifier
            for package in baseline.catalog.packages
            if package_id(package.id) in attached
            for identifier in package.skills
            if retain_all or identifier not in available
        }

    async def _plan_user(
        self,
        release: VerifiedRelease,
        user_id: int,
        user: dict[str, Any] | None,
        reserved_ids: set[str],
        *,
        restoring: bool = False,
        baseline_release: VerifiedRelease | None = None,
    ) -> list[dict[str, Any]]:
        """Plan one owner's files without mixing identities or exposing their results."""
        entries: list[dict[str, Any]] = []
        rows = self.services.agent_repo.list_by_user(user_id, include_disabled=True)
        bindings = user["experts"] if user is not None else {}
        bound_ids = {binding["agent_id"] for binding in bindings.values()}
        legacy = await self.existing_templates(user_id) if user is not None else {}
        names = {row.name for row in rows}
        for expert in release.catalog.experts if user is not None else []:
            binding = bindings.get(expert.id)
            if binding and binding.get("personal_copy"):
                continue
            if binding and binding["installed"] and not self.manager.get_row(binding["agent_id"]):
                # A customer deliberately removed this expert; do not resurrect it.
                continue
            if binding is None:
                candidates = sorted(
                    {
                        agent_id
                        for identifier in [expert.id, *expert.legacy_ids]
                        for agent_id in legacy.get(identifier, [])
                        if agent_id not in bound_ids
                    }
                )
                if len(candidates) == 1:
                    binding = {"agent_id": candidates[0], "installed": True}
                else:
                    agent_id = new_short_id()
                    while agent_id in reserved_ids or self.manager.get_row(agent_id):
                        agent_id = new_short_id()
                    binding = {"agent_id": agent_id, "installed": False}
                bindings[expert.id] = binding
            reserved_ids.add(binding["agent_id"])
            bound_ids.add(binding["agent_id"])
            row = self.manager.get_row(binding["agent_id"])
            if row and row.user_id != user_id:
                raise ContentError("managed expert ownership changed")
            name = expert.name
            suffix = 1
            while name in names:
                suffix += 1
                name = f"{expert.name} · {suffix}"
            names.add(name)
            selected = await self.installed_skills(binding["agent_id"], release, expert.id)
            entries.append(
                {
                    "agent_id": binding["agent_id"],
                    "user_id": user_id,
                    "expert_id": expert.id,
                    "new": not binding["installed"],
                    "name": name,
                    "skills": sorted(selected),
                    "personal_skills": sorted(
                        self._restore_linked_skills(
                            binding["agent_id"],
                            release,
                            baseline_release,
                            expert_id=expert.id,
                            skill_ids=selected,
                        )
                    ),
                }
            )
        if restoring:
            offered = {expert.id for expert in release.catalog.experts}
            for expert_id, binding in bindings.items():
                if expert_id in offered or binding.get("personal_copy"):
                    continue
                row = self.manager.get_row(binding["agent_id"])
                if row is None or not binding["installed"]:
                    continue
                if row.user_id != user_id:
                    raise ContentError("managed expert ownership changed")
                # Keep newer-only experts and their files as personal copies. Persist
                # the choice so a later upgrade cannot silently take ownership again.
                binding["personal_copy"] = True
                entries.append(
                    {
                        "agent_id": row.agent_id,
                        "user_id": user_id,
                        "expert_id": expert_id,
                        "new": False,
                        "name": row.name,
                        "skills": [],
                        "retained_expert": True,
                        "personal_skills": sorted(
                            self._restore_linked_skills(
                                row.agent_id, release, baseline_release, retain_all=True
                            )
                        ),
                    }
                )
        for row in rows:
            if row.agent_id in bound_ids:
                continue
            selected = await self.installed_skills(row.agent_id, release)
            personal = self._restore_linked_skills(
                row.agent_id, release, baseline_release, skill_ids=selected
            )
            if selected or personal:
                entries.append(
                    {
                        "agent_id": row.agent_id,
                        "user_id": user_id,
                        "expert_id": None,
                        "new": False,
                        "name": row.name,
                        "skills": sorted(selected),
                        "personal_skills": sorted(personal),
                    }
                )
        return entries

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
            for owner, installed in journal["next_state"]["users"].items():
                if installed["version"] == journal["version"] and self.services.user_repo.get(
                    int(owner)
                ):
                    await asyncio.to_thread(
                        atomic_json,
                        self.root / "receipts" / f"{owner}.json",
                        {
                            "version": journal["version"],
                            "status": journal.get("receipt_status", "installed"),
                            "error_code": "",
                        },
                    )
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

    async def apply(
        self,
        release: VerifiedRelease,
        user_id: int,
        *,
        baseline_release: VerifiedRelease | None = None,
        restore_from: str | None = None,
    ) -> dict[str, Any]:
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
                if restore_from is not None:
                    if active != restore_from:
                        raise ContentError(
                            "installed version changed; check again before restoring"
                        )
                    if version_tuple(release.catalog.version) >= version_tuple(restore_from):
                        raise ContentError("restore requires an older version")
                    if baseline_release is None or baseline_release.catalog.version != restore_from:
                        raise ContentError("restore requires the verified current baseline")
                elif active and version_tuple(release.catalog.version) < version_tuple(active):
                    raise ContentError("automatic content downgrade refused")
                await asyncio.to_thread(self.packages.prepare, release)
                shared_source = await asyncio.to_thread(self.shared_source, release)
                original = await asyncio.to_thread(self.state)
                next_state = copy.deepcopy(original)
                next_state["users"].setdefault(str(user_id), {"version": None, "experts": {}})
                # Package projections are global. Prepare every existing owner's company
                # content in the same transaction before changing that shared pointer.
                owners = {row.id for row in self.services.user_repo.list(include_disabled=True)}
                if user_id not in owners:
                    raise ContentError("content update owner no longer exists")
                reserved_ids: set[str] = set()
                entries = []
                for owner_id in sorted(owners):
                    entries.extend(
                        await self._plan_user(
                            release,
                            owner_id,
                            next_state["users"].get(str(owner_id)),
                            reserved_ids,
                            restoring=restore_from is not None,
                            baseline_release=baseline_release if restore_from is not None else None,
                        )
                    )
                rollback_state = copy.deepcopy(next_state)
                # Adoption of a newer-only expert is committed with the files, not during
                # preparation. Failed restores must leave it following its original version.
                for owner_id, owner in rollback_state["users"].items():
                    old_bindings = original["users"].get(owner_id, {}).get("experts", {})
                    for identifier, binding in owner["experts"].items():
                        if not old_bindings.get(identifier, {}).get("personal_copy"):
                            binding.pop("personal_copy", None)
                for entry in entries:
                    if entry["expert_id"] is not None:
                        owner = next_state["users"][str(entry["user_id"])]
                        owner["experts"][entry["expert_id"]]["installed"] = True
                for owner_id in owners:
                    owner = next_state["users"].get(str(owner_id))
                    if owner is not None:
                        owner["version"] = release.catalog.version
                        owner["default_skills_seeded"] = True
                journal = {
                    "phase": "prepare",
                    "version": release.catalog.version,
                    "entries": entries,
                    "next_state": next_state,
                    "rollback_state": rollback_state,
                    "receipt_status": "restored" if restore_from is not None else "installed",
                }
                await asyncio.to_thread(atomic_json, pending, journal)
                results: list[tuple[int, dict[str, Any]]] = []
                try:
                    for entry in entries:
                        agent_id, expert_id = entry["agent_id"], entry["expert_id"]
                        row = self.manager.get_row(agent_id)
                        if row is None:
                            expert = next(e for e in release.catalog.experts if e.id == expert_id)

                            async def initialize(
                                row: Any, workspace: Any, template_id: str = expert_id
                            ) -> None:
                                from .shared_workspace import shared_workspace

                                if callable(getattr(workspace.backend, "_resolve_path", None)):
                                    workspace = shared_workspace(
                                        workspace.backend,
                                        workspace.workspace_dir,
                                        self.workspace_content(row.agent_id).root,
                                        workspace.system_files_path,
                                    )
                                results.append(
                                    (
                                        row.user_id,
                                        await self.workspace_content(row.agent_id).apply(
                                            workspace,
                                            release,
                                            template_id,
                                            defer_commit=True,
                                            shared_source=shared_source,
                                        ),
                                    )
                                )
                                self.services.agent_repo.set_enabled(row.agent_id, False)

                            await self.manager.create(
                                AgentCreateSpec(
                                    agent_id=agent_id,
                                    user_id=entry["user_id"],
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
                                (
                                    entry["user_id"],
                                    await self.workspace_content(agent_id).apply(
                                        workspace,
                                        release,
                                        expert_id,
                                        skill_ids=set(entry["skills"]),
                                        baseline_release=baseline_release,
                                        allow_downgrade=restore_from is not None,
                                        personal_skill_ids=set(entry.get("personal_skills", [])),
                                        defer_commit=True,
                                    ),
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
                result = {
                    "version": release.catalog.version,
                    "experts": sum(
                        e["expert_id"] is not None
                        and e["user_id"] == user_id
                        and not e.get("retained_expert")
                        for e in entries
                    ),
                    "personal_copies": sum(
                        len(result["personal_copies"])
                        for owner, result in results
                        if owner == user_id
                    ),
                }
                if restore_from is not None:
                    result["retained_experts"] = sum(
                        bool(e.get("retained_expert")) and e["user_id"] == user_id for e in entries
                    )
                return result
        finally:
            # A failed recovery stays closed until restart/recovery; admitting tasks could
            # expose a mixture of versions. Ordinary preflight failures release immediately.
            if settled or not (self.root / "pending.json").exists():
                self.manager.end_content_update()
