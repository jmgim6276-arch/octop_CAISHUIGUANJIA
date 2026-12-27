"""Authenticated client checks and installation with durable, content-free receipts."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from octop import __version__
from octop.infra.agents.client_startup import startup_for
from octop.infra.agents.manager import AgentManager
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User

from .bundle import read_bounded
from .catalog import ContentError, parse_json, sha256
from .changes import ContentChanges
from .client import ReleaseCache
from .download import ContentDownload
from .install import ContentInstaller
from .release import MAX_ARCHIVE_BYTES, MAX_MANIFEST_BYTES, verify_descriptor, version_tuple
from .runtime import bundle_capabilities, capabilities, trusted_keys

logger = logging.getLogger(__name__)


class ContentUpdates:
    def __init__(self, services: SharedServices, manager: AgentManager) -> None:
        self.services = services
        self.installer = ContentInstaller(services, manager)
        self.lock = asyncio.Lock()

    async def login(self, username: str, password: str) -> tuple[User, str]:
        """A bundled customer login returns only after first-use content is ready."""
        accounts = self.services.company_client
        assert accounts is not None
        async with self.lock:
            manager = self.installer.manager
            if not manager.begin_content_edit():
                raise OctopError.localized(ErrorCode.COMPANY_CONTENT_BUSY)
            try:
                user, session = await accounts.login(username, password)
                if accounts.profile(user.id).get("access") == "restricted":
                    return user, session
                if (
                    self.services.settings_repo.get("company:model:status:" + str(user.id))
                    == "ready"
                ):
                    manager.sync_company_model_catalog()
            finally:
                manager.end_content_edit()
            try:
                await self._prepare_first_login(user, session)
                if startup := startup_for(manager):
                    startup.activate(user.id)
            except (Exception, asyncio.CancelledError):
                # No local token was returned. Do not keep an orphan remote login.
                try:
                    await accounts.logout(session, user.id)
                except Exception:
                    logger.warning("Unable to revoke incomplete company login")
                raise
            return user, session

    async def _prepare_first_login(self, user: User, session: str) -> None:
        state = await asyncio.to_thread(self.installer.state)
        installed = state["users"].get(str(user.id), {})
        if installed.get("version") and installed.get("default_skills_seeded"):
            return
        download = await self.download_service()
        active = await asyncio.to_thread(self.installer.packages.version)
        # The local cache can belong to a different customer. Verify the
        # signed head for this account before using any shared content.
        latest = await download.check(user.id, session)
        if not latest:
            raise ContentError("no published company content is available")
        if active:
            if version_tuple(latest["version"]) < version_tuple(active):
                raise OctopError.localized(ErrorCode.COMPANY_CONTENT_ACCOUNT_MISMATCH)
            # Another local member already chose this version. Joining must not
            # silently upgrade or downgrade the other members' shared content.
            try:
                verified = await asyncio.to_thread(download.cache.load, active)
            except (FileNotFoundError, PermissionError):
                # Fetch only the exact active version. Other members may still
                # depend on it; a changed server head cannot replace it here.
                verified = await download.restore(user.id, session, active)
            if (
                latest["version"] == active
                and latest["signature"]["release"] != verified.descriptor.model_dump()
            ):
                raise ContentError("active and published release identities disagree")
        else:
            root = Path(self.services.config.company_content_bundle_dir)
            if not root.is_absolute():
                root = self.services.paths.root / root
            envelope = await asyncio.to_thread(read_bounded, root / "release.json", 65_536)
            bundled = verify_descriptor(envelope, download.cache.trusted_keys).release
            if version_tuple(latest["version"]) < version_tuple(bundled.version):
                raise OctopError.localized(ErrorCode.COMPANY_CONTENT_ACCOUNT_MISMATCH)
            if latest["version"] != bundled.version:
                verified = await download.download(user.id, session, latest["version"])
            else:
                if latest["signature"]["release"] != bundled.model_dump():
                    raise ContentError("bundled and published release identities disagree")
                payload = await asyncio.to_thread(
                    read_bounded, root / "content.zip", MAX_ARCHIVE_BYTES
                )
                verified = await asyncio.to_thread(download.cache.stage, payload, envelope)
        await download.accounts.verify(session, user.id, force=True)
        await self.installer.apply(
            verified, user.id, baseline_release=verified if active else None, first_login=True
        )
        await self.flush_receipt(download, user.id, session)

    def _release_cache(self, trust: str, supported: set[str]) -> ReleaseCache:
        path = Path(trust)
        if not path.is_absolute():
            path = self.services.paths.root / path
        return ReleaseCache(
            self.installer.root / "cache",
            trusted_keys(path),
            app_version=__version__,
            capabilities=supported,
            public_root=(
                self.installer.public_root / "cache" if self.installer.public_root else None
            ),
        )

    def archived_experts(self) -> set[tuple[int, str]]:
        """Read-only projection. Never retire by display name, template or local files."""
        trust = self.services.config.company_content_trust_file
        if not trust:
            return set()
        try:
            active = self.installer.packages.version()
            if not active:
                return set()
            # Trust only the installed signed roster, not a newer download or server head.
            # Listing agents must not probe runtimes, re-stage a ZIP or touch workspaces.
            cache = self._release_cache(trust, set())
            root = cache.release_root(active)
            signed = verify_descriptor(
                read_bounded(root / "release.json", 16_384), cache.trusted_keys
            ).release
            raw = read_bounded(root / "source" / "catalog.json", MAX_MANIFEST_BYTES)
            if signed.version != active or sha256(raw) != signed.catalog_sha256:
                return set()
            current = {e["id"] for e in parse_json(raw)["experts"]}
            return {
                (int(uid), binding["agent_id"])
                for uid, owner in self.installer.state()["users"].items()
                if owner.get("version") == active
                for expert_id, binding in owner["experts"].items()
                if expert_id not in current
                and binding.get("installed") is True
                and not binding.get("personal_copy")
            }
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            # An unavailable cache must not hide previously accessible work.
            logger.warning("Company expert archive status unavailable")
            return set()

    async def download_service(self) -> ContentDownload:
        accounts = self.services.company_client
        trust = self.services.config.company_content_trust_file
        if accounts is None or not trust:
            raise OctopError(ErrorCode.COMPANY_CONTENT_INVALID, "content updates not configured")
        bundle = self.services.config.company_content_bundle_dir
        supported = (
            await asyncio.to_thread(bundle_capabilities, Path(bundle), capabilities)
            if bundle
            else await asyncio.to_thread(capabilities)
        )
        cache = await asyncio.to_thread(self._release_cache, trust, supported)
        return ContentDownload(accounts, cache)

    async def flush_receipt(self, download: ContentDownload, user_id: int, session: str) -> bool:
        path = self.installer.root / "receipts" / f"{user_id}.json"
        if not path.exists():
            return True
        data = parse_json(await asyncio.to_thread(path.read_bytes))
        try:
            await download.receipt(user_id, session, **data)
        except OctopError:
            # Successful local installation remains successful even if its acknowledgement
            # needs retrying. No token, local path, chat or business document is uploaded.
            return False
        await asyncio.to_thread(path.unlink)
        return True

    async def check(self, user_id: int, session: str) -> dict[str, Any]:
        async with self.lock:
            download = await self.download_service()
            latest = await download.check(user_id, session)
            acknowledged = await self.flush_receipt(download, user_id, session)
            state = await asyncio.to_thread(self.installer.state)
            installed = state["users"].get(str(user_id), {}).get("version")
            return {
                "installed_version": installed,
                "latest": latest,
                "receipt_pending": not acknowledged,
            }

    async def with_skill_sources(
        self, agent_id: str, rows: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Use recorded source IDs for badges, without scanning customer files."""

        def read_sources() -> dict[str, dict[str, str]]:
            return self.installer.workspace_content(agent_id).skill_sources()

        try:
            sources = await asyncio.to_thread(read_sources)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            # A damaged local baseline must not make installed skills inaccessible.
            logger.warning("Company skill bindings unavailable for this workspace")
            return rows
        return [
            {**row, "company_source": sources[row["slug"]]}
            if row.get("kind") == "workspace" and row.get("slug") in sources
            else row
            for row in rows
        ]

    async def changes(self, user_id: int, session: str, version: str) -> ContentChanges:
        # A read-only preview must not keep installation waiting on a network request.
        async with self.lock:
            state = await asyncio.to_thread(self.installer.state)
            installed = state["users"].get(str(user_id), {}).get("version")
        download = await self.download_service()
        result = await download.changes(user_id, session, installed, version)
        async with self.lock:
            state = await asyncio.to_thread(self.installer.state)
            if state["users"].get(str(user_id), {}).get("version") != installed:
                raise ContentError("installed version changed; check again")
        return result

    async def history(
        self, user_id: int, session: str, before: str | None = None
    ) -> dict[str, Any]:
        async with self.lock:
            download = await self.download_service()
            state = await asyncio.to_thread(self.installer.state)
            installed = state["users"].get(str(user_id), {}).get("version")
            if not installed:
                return {"installed_version": None, "releases": [], "next_before": None}
            if before is not None and version_tuple(before) > version_tuple(installed):
                raise ContentError("release history starts after installed version")
            history = await download.history(user_id, session, before or installed)
            return {"installed_version": installed, **history}

    async def restore(
        self, user_id: int, session: str, version: str, expected_current_version: str
    ) -> dict[str, Any]:
        if self.lock.locked():
            raise OctopError(ErrorCode.COMPANY_CONTENT_BUSY, "content operation in progress")
        async with self.lock:
            state = await asyncio.to_thread(self.installer.state)
            active = await asyncio.to_thread(self.installer.packages.version)
            installed = state["users"].get(str(user_id), {}).get("version")
            if active != expected_current_version or installed != expected_current_version:
                raise ContentError("installed version changed; check again before restoring")
            if version_tuple(version) >= version_tuple(expected_current_version):
                raise ContentError("restore requires an older version")
            download = await self.download_service()
            verified = await download.restore(user_id, session, version)
            await download.accounts.verify(session, user_id, force=True)
            baseline = await asyncio.to_thread(download.cache.load, expected_current_version)
            result = await self.installer.apply(
                verified,
                user_id,
                baseline_release=baseline,
                restore_from=expected_current_version,
            )
            acknowledged = await self.flush_receipt(download, user_id, session)
            return {**result, "receipt_pending": not acknowledged}

    async def install(self, user_id: int, session: str, version: str) -> dict[str, Any]:
        if self.lock.locked():
            raise OctopError(ErrorCode.COMPANY_CONTENT_BUSY, "content operation in progress")
        async with self.lock:
            download = await self.download_service()
            verified = await download.download(user_id, session, version)
            # The account may have expired or been revoked during a large download.
            await download.accounts.verify(session, user_id, force=True)
            active = await asyncio.to_thread(self.installer.packages.version)
            baseline = await asyncio.to_thread(download.cache.load, active) if active else None
            result = await self.installer.apply(verified, user_id, baseline_release=baseline)
            # The durable installer queued receipts for every affected owner. Only
            # this caller's receipt is sent; others wait for their own authenticated check.
            acknowledged = await self.flush_receipt(download, user_id, session)
            return {**result, "receipt_pending": not acknowledged}


def client_error(exc: Exception) -> OctopError:
    if isinstance(exc, OctopError):
        return exc
    if isinstance(exc, (ContentError, ValueError)):
        logger.info("Company content update rejected: %s", exc)
        return OctopError(ErrorCode.COMPANY_CONTENT_INVALID, "content update rejected")
    logger.error("Company content update storage failure", exc_info=exc)
    return OctopError(ErrorCode.COMPANY_CONTENT_STORAGE, "content update storage failure")


def updates_for(server: Any) -> ContentUpdates:
    if not server.services or not server.app_runtime:
        raise OctopError(ErrorCode.SETUP_REQUIRED, "application is not initialized")
    service = getattr(server.app_runtime, "content_updates", None)
    if service is None or service.services is not server.services:
        service = ContentUpdates(server.services, server.app_runtime.agent_registry)
        server.app_runtime.content_updates = service
    return service
