"""Broker a company device session for short-lived native access and optional workspace tickets."""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
import jwt
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator

from octop.infra.company_accounts.client import CompanyClient
from octop.infra.company_accounts.service import CompanyAccounts, digest
from octop.infra.errors import OctopError
from octop.infra.taxdesk.runtime import VERSION

_DENIALS = {"sso_not_bound", "entitlement_inactive", "device_limit_reached"}
_INFO = (
    "account_id",
    "username",
    "status",
    "can_start_work",
    "entitlement",
    "authorization_revision",
    "scope",
)


def _origin(value: str) -> str:
    url = urlsplit(value)
    if (
        not url.hostname
        or url.username is not None
        or url.password is not None
        or value != f"{url.scheme}://{url.netloc}"
        or "\\" in value
        or url.scheme != "https"
        and not (url.scheme == "http" and url.hostname == "127.0.0.1")
        or url.port == 0
    ):
        raise ValueError("invalid cloud origin")
    return value


class WorkspaceAccess(BaseModel):
    """Optional, purpose-specific bearer tickets. Never part of the company response."""

    model_config = ConfigDict(extra="forbid", strict=True)
    content_token: str | None = Field(
        default=None, repr=False, pattern=r"^[A-Za-z0-9_.:-]{64,1024}$"
    )
    feedback_token: str | None = Field(
        default=None, repr=False, pattern=r"^[A-Za-z0-9_.:-]{64,1024}$"
    )
    expires_at: int

    def usable(self, grant: Grant) -> bool:
        tokens = [x for x in (self.content_token, self.feedback_token) if x]
        return (
            bool(tokens)
            and len(set(tokens)) == len(tokens)
            and grant.access_token not in tokens
            and time.time() + 1 < self.expires_at <= grant.expires_at
        )


async def _workspace(grant: Grant) -> WorkspaceAccess | None:
    # Only the local backend negotiates the extra tickets. Existing payroll-only
    # servers may return 404, and local calculators must remain usable offline.
    try:
        async with (
            asyncio.timeout(4),
            httpx.AsyncClient(trust_env=False, timeout=3, follow_redirects=False) as client,
            client.stream(
                "POST",
                grant.origin + "/api/v2/sso/workspace",
                headers={
                    "Authorization": "Bearer " + grant.access_token,
                    "Accept-Encoding": "identity",
                },
                json={},
            ) as reply,
        ):
            if (
                reply.status_code != 200
                or reply.headers.get("content-encoding", "identity") != "identity"
            ):
                return None
            body = bytearray()
            async for chunk in reply.aiter_bytes():
                if len(body) + len(chunk) > 4096:
                    return None
                body.extend(chunk)
            access = WorkspaceAccess.model_validate_json(body)
            return access if access.usable(grant) else None
    except (httpx.HTTPError, TimeoutError, ValueError):
        return None


class Grant(BaseModel):
    """Never return this object to the dashboard or persist it on the desktop."""

    origin: str
    access_token: str = Field(repr=False, pattern=r"^[A-Za-z0-9_-]{64}$")
    device_id: UUID
    account_id: str = Field(pattern=r"^[1-9][0-9]{0,23}$")
    expires_at: int
    info: dict[str, Any] = Field(repr=False)

    _workspace_access: WorkspaceAccess | None = PrivateAttr(default=None)

    def native_payload(self) -> dict[str, Any]:
        payload = self.model_dump(mode="json")
        access = self._workspace_access
        if access and access.usable(self):
            payload["workspace"] = access.model_dump(exclude_none=True)
        return payload

    @field_validator("origin")
    @classmethod
    def validate_origin(cls, value: str) -> str:
        return _origin(value)

    def validate_session(self) -> None:
        if (
            str(self.info.get("account_id")) != self.account_id
            or self.info.get("can_start_work") is not True
            or self.info.get("status") != "active"
            or self.info.get("scope") != ["account:read", "payroll-mail"]
            or not time.time() + 1 < self.expires_at <= time.time() + 905
            or len(self.model_dump_json().encode()) > 24000
        ):
            raise ValueError("invalid tax session")
        self.info["account_id"] = self.account_id

    def revoke(self) -> None:
        if self.expires_at <= time.time():
            return
        try:
            with httpx.Client(trust_env=False, timeout=4, follow_redirects=False) as client:
                client.post(
                    self.origin + "/api/v2/logout",
                    headers={"Authorization": "Bearer " + self.access_token},
                    json={},
                )
        except (httpx.HTTPError, ValueError):
            # No durable refresh grant. A disconnected client cannot extend the session.
            pass


def _configuration() -> tuple[str, bytes] | None:
    # Authority only. This path and its contents are never part of a desktop package.
    path = os.environ.get("KXCZ_TAX_ADVISOR_SSO_FILE")
    if not path:
        return None
    config = json.loads(Path(path).read_bytes())
    key = config["secret"]
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", key):
        raise ValueError("invalid SSO configuration")
    return _origin(config["origin"].rstrip("/")), bytes.fromhex(key)


def _assertion(key: bytes, identity: dict[str, Any], device: str) -> str:
    subject = identity["account_id"] + ":" + identity["member_id"]
    now = int(time.time())
    until = min(identity["expires_at"], identity["session_expires_at"])
    # Derive a separate, stable device for each tenant/member and existing software device.
    handle = (subject + "\0" + device).encode()
    installation = UUID(
        bytes=hmac.digest(key, b"installation\0" + handle, "sha256")[:16], version=4
    )
    return jwt.encode(
        {
            "iss": "caishui-guanjia",
            "aud": "shuicanmou",
            "sub": subject,
            "iat": now,
            "exp": min(now + 60, until),
            "until": until,
            "jti": str(uuid4()),
            "installation_id": str(installation),
            "device_secret": hmac.digest(key, b"device\0" + handle, "sha256").hex(),
            "device_name": "财税管家",
            "client_version": VERSION,
            "window_slot": 0,
        },
        key,
        algorithm="HS256",
    )


async def exchange(svc: CompanyAccounts, token: str) -> dict[str, Any]:
    """Authority endpoint. No client-supplied account, role, destination or device."""
    identity = svc.inspect(token)
    row = svc.repo.session(digest(token))
    if not row or row["session_id"] != identity["session_id"]:
        return {"state": "unavailable"}
    try:
        config = _configuration()
        if not config:
            return {"state": "disabled"}
        origin, key = config
        assertion = _assertion(key, identity, row["device_id"])
        async with httpx.AsyncClient(timeout=7, trust_env=False, follow_redirects=False) as client:
            response = await client.post(
                origin + "/api/v2/sso/exchange", json={"assertion": assertion}
            )
        if len(response.content) > 48000:
            raise ValueError("oversized response")
        data = response.json()
        if response.status_code != 200:
            code = data.get("code")
            return {"state": code if code in _DENIALS else "unavailable"}
        if data["token_type"] != "Bearer" or not isinstance(data["info"], dict):
            raise ValueError("unsupported SSO response")
        live = svc.inspect(token)
        if any(live[k] != identity[k] for k in ("account_id", "member_id", "session_id")):
            raise ValueError("membership changed")
        grant = Grant(
            origin=origin,
            access_token=data["access_token"],
            account_id=str(data["account_id"]),
            device_id=data["device_id"],
            expires_at=data["token_expires_at"],
            info={k: data["info"][k] for k in _INFO if k in data["info"]},
        )
        grant.validate_session()
        if grant.expires_at > min(live["session_expires_at"], live["expires_at"]):
            raise ValueError("grant outlives subscription")
        return {"state": "connected", "cloud": grant.model_dump(mode="json")}
    except (httpx.HTTPError, OSError, TypeError, ValueError, AttributeError, KeyError):
        return {"state": "unavailable"}


async def connect(client: CompanyClient, ref: str, uid: int) -> tuple[str, Grant | None]:
    try:
        binding = client.binding(ref, uid)
        result = await client.request("tax-advisor", token=binding["remote_token"], timeout=12)
        if result["state"] != "connected":
            state = result["state"]
            return (state if state in _DENIALS or state == "disabled" else "unavailable"), None
        grant = Grant.model_validate(result["cloud"])
        grant.validate_session()
        # Both calls can outlive a logout or a switch of company membership.
        # Do not deliver either grant to a new binding, even on cancellation.
        deliver = False
        try:
            if client.binding(ref, uid)["remote_token"] != binding["remote_token"]:
                return "unavailable", None
            grant._workspace_access = await _workspace(grant)
            grant.validate_session()
            if client.binding(ref, uid)["remote_token"] == binding["remote_token"]:
                deliver = True
                return "connected", grant
        finally:
            if not deliver:
                await asyncio.to_thread(grant.revoke)
    except (TypeError, ValueError, KeyError, OctopError):
        pass
    return "unavailable", None
