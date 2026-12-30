"""Bounded content downloads using existing company device credentials and pinned keys."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from octop.infra.company_accounts.client import CompanyClient
from octop.infra.errors import ErrorCode, OctopError

from .catalog import OPPORTUNITY_PUBLIC, ContentError, canonical_json, parse_json
from .changes import ContentChanges, SignedChanges
from .client import ReleaseCache
from .release import MAX_MANIFEST_BYTES, VerifiedRelease, verify_descriptor, version_tuple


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
        headers = {
            "Authorization": "Bearer " + binding["remote_token"],
            "X-KXCZ-App-Version": self.cache.app_version,
        }
        if OPPORTUNITY_PUBLIC in self.cache.capabilities:
            headers["X-KXCZ-Content-Features"] = OPPORTUNITY_PUBLIC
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
                if response.status_code == 426:
                    raise OctopError.localized(ErrorCode.COMPANY_CLIENT_UPGRADE_REQUIRED)
                if response.status_code == 400:
                    raise ContentError("content request rejected; refresh available versions")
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
        return self._metadata(release)

    def _metadata(self, release: Any) -> dict[str, Any]:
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

    async def changes(
        self, user_id: int, session: str, installed: str | None, version: str
    ) -> ContentChanges:
        target = version_tuple(version)
        path = "changes?version=" + version
        if installed is not None:
            if version_tuple(installed) >= target:
                raise ContentError("comparison requires a newer version")
            path += "&from_version=" + installed
        data = await self._request(user_id, session, path, limit=MAX_MANIFEST_BYTES)
        result = SignedChanges.model_validate(parse_json(data)).verify(self.cache.trusted_keys)
        if (result.from_version, result.to_version) != (installed, version):
            raise ContentError("content comparison versions changed; check again")
        return result

    async def history(self, user_id: int, session: str, before: str) -> dict[str, Any]:
        boundary = version_tuple(before)
        response = parse_json(
            await self._request(user_id, session, "releases?before=" + before, limit=1_048_576)
        )
        if not isinstance(response, dict) or not isinstance(response.get("releases"), list):
            raise ContentError("invalid release history response")
        if len(response["releases"]) > 50:
            raise ContentError("release history exceeds page limit")
        releases = [self._metadata(row) for row in response["releases"]]
        previous = boundary
        for row in releases:
            current = version_tuple(row["version"])
            if current >= previous:
                raise ContentError("invalid release history ordering")
            previous = current
        cursor = response.get("next_before")
        if cursor is not None and (not releases or cursor != releases[-1]["version"]):
            raise ContentError("invalid release history cursor")
        return {"releases": releases, "next_before": cursor}

    async def restore(self, user_id: int, session: str, version: str) -> VerifiedRelease:
        """Explicit old-version selection still requires live authority and pinned trust."""
        version_tuple(version)

        async def metadata() -> dict[str, Any]:
            release = self._metadata(
                parse_json(
                    await self._request(
                        user_id, session, "release?version=" + version, limit=65_536
                    )
                )
            )
            if release["version"] != version:
                raise ContentError("restoration release identity changed")
            return release

        release = await metadata()
        payload = await self._request(
            user_id, session, "download?version=" + version, limit=release["size"]
        )
        # A large download may outlive withdrawal. Recheck before admitting its bytes.
        current = await metadata()
        if current["signature"] != release["signature"]:
            raise ContentError("restoration release identity changed")
        return await asyncio.to_thread(
            self.cache.stage, payload, canonical_json(release["signature"]), allow_downgrade=True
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
