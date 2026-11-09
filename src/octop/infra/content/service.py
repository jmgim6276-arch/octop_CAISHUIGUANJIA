"""Authenticated client checks and installation with durable, content-free receipts."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from octop import __version__
from octop.infra.agents.manager import AgentManager
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError

from .catalog import ContentError, parse_json
from .client import ReleaseCache
from .download import ContentDownload
from .install import ContentInstaller
from .runtime import capabilities, trusted_keys
from .storage import atomic_json

logger = logging.getLogger(__name__)


class ContentUpdates:
    def __init__(self, services: SharedServices, manager: AgentManager) -> None:
        self.services = services
        self.installer = ContentInstaller(services, manager)
        self.lock = asyncio.Lock()

    async def download_service(self) -> ContentDownload:
        accounts = self.services.company_client
        trust = self.services.config.company_content_trust_file
        if accounts is None or not trust:
            raise OctopError(ErrorCode.COMPANY_CONTENT_INVALID, "content updates not configured")
        path = Path(trust)
        if not path.is_absolute():
            path = self.services.paths.root / path
        keys = await asyncio.to_thread(trusted_keys, path)
        supported = await asyncio.to_thread(capabilities)
        cache = ReleaseCache(
            self.installer.root / "cache", keys, app_version=__version__, capabilities=supported
        )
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

    async def install(self, user_id: int, session: str, version: str) -> dict[str, Any]:
        if self.lock.locked():
            raise OctopError(ErrorCode.COMPANY_CONTENT_BUSY, "content operation in progress")
        async with self.lock:
            download = await self.download_service()
            verified = await download.download(user_id, session, version)
            # The account may have expired or been revoked during a large download.
            await download.accounts.verify(session, user_id, force=True)
            result = await self.installer.apply(verified, user_id)
            await asyncio.to_thread(
                atomic_json,
                self.installer.root / "receipts" / f"{user_id}.json",
                {"version": version, "status": "installed", "error_code": ""},
            )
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
