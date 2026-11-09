"""Bounded content downloads using existing company device credentials and pinned keys."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from octop.infra.company_accounts.client import CompanyClient
from octop.infra.errors import ErrorCode, OctopError

from .catalog import ContentError, canonical_json, parse_json
from .client import ReleaseCache
from .release import VerifiedRelease, verify_descriptor


class ContentDownload:
    def __init__(self, accounts: CompanyClient, cache: ReleaseCache) -> None:
        self.accounts = accounts
        self.cache = cache

    async def _request(
        self,
        user_id: int,
        session: str,
        path: str,
        *,
        limit: int,
        body: dict[str, Any] | None = None,
    ) -> bytes:
        binding = self.accounts.binding(session, user_id)
        headers = {"Authorization": "Bearer " + binding["remote_token"]}
        try:
            async with (
                httpx.AsyncClient(
                    timeout=httpx.Timeout(60, connect=8),
                    follow_redirects=False,
                    trust_env=False,
                    transport=self.accounts.transport,
                ) as client,
                client.stream(
                    "POST" if body is not None else "GET",
                    self.accounts.url + "/api/company-content/" + path,
                    headers=headers,
                    json=body,
                ) as response,
            ):
                if response.status_code in {401, 403}:
                    raise OctopError(
                        ErrorCode.COMPANY_SESSION_REVOKED, "company content access denied"
                    )
                if not response.is_success:
                    raise OctopError(
                        ErrorCode.COMPANY_AUTH_UNAVAILABLE, "company content unavailable"
                    )
                size = response.headers.get("content-length")
                if size is not None and (not size.isdigit() or int(size) > limit):
                    raise ContentError("content response exceeds declared size")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(data) + len(chunk) > limit:
                        raise ContentError("content response exceeds declared size")
                    data.extend(chunk)
                return bytes(data)
        except httpx.HTTPError as exc:
            raise OctopError(
                ErrorCode.COMPANY_AUTH_UNAVAILABLE, "company content unavailable"
            ) from exc

    async def check(self, user_id: int, session: str) -> dict[str, Any] | None:
        response = parse_json(await self._request(user_id, session, "latest", limit=65_536))
        if not isinstance(response, dict):
            raise ContentError("invalid latest release response")
        release = response.get("release")
        if release is None:
            return None
        if not isinstance(release, dict):
            raise ContentError("invalid latest release response")
        signed = verify_descriptor(
            canonical_json(release.get("signature")), self.cache.trusted_keys
        )
        if release.get("version") != signed.release.version or release.get("status") != "stable":
            raise ContentError("invalid stable release identity")
        return {
            "version": signed.release.version,
            "size": signed.release.size,
            "notes": str(release.get("notes", ""))[:4000],
            "signature": signed.model_dump(),
        }

    async def download(self, user_id: int, session: str, version: str) -> VerifiedRelease:
        # Re-check immediately before download: withdrawn/replaced heads cannot be installed
        # using an old UI selection. The URL and size come from authenticated metadata.
        release = await self.check(user_id, session)
        if not release or release["version"] != version:
            raise ContentError("release changed; check again")
        payload = await self._request(
            user_id, session, "download?version=" + version, limit=release["size"]
        )
        return await asyncio.to_thread(
            self.cache.stage, payload, canonical_json(release["signature"])
        )

    async def receipt(
        self,
        user_id: int,
        session: str,
        *,
        version: str,
        status: str,
        error_code: str = "",
    ) -> None:
        await self._request(
            user_id,
            session,
            "receipt",
            limit=65_536,
            body={
                "version": version,
                "status": status,
                "error_code": error_code,
            },
        )
