"""Online-only desktop account bridge; remote credentials never enter the browser JWT."""

from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
import socket
import time
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from octop.infra.company_accounts.service import digest
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User
from octop.infra.users.manager import UserManager
from octop.infra.users.permissions import PERMISSIONS
from octop.infra.utils.ulid import new_ulid


class RemoteIdentity(BaseModel):
    account_id: str = Field(min_length=1)
    account_name: str
    member_id: str = Field(min_length=1)
    kind: Literal["owner", "member"]
    username: str
    display_name: str
    expires_at: int
    session_expires_at: int
    session_id: str


class CompanyClient:
    def __init__(
        self,
        services: SharedServices,
        users: UserManager | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.services = services
        self.users = users
        self.transport = transport
        self.url = services.config.company_auth_url.rstrip("/")
        self.checked: dict[str, tuple[float, RemoteIdentity]] = {}
        self.failures: dict[str, tuple[float, ErrorCode, int]] = {}
        self.locks: dict[str, asyncio.Lock] = {}
        self.provision_lock = asyncio.Lock()
        from octop.infra.company_accounts.model_client import CompanyModelAccess

        self.models = CompanyModelAccess(self)

    async def request(
        self,
        path: str,
        *,
        token: str = "",
        body: dict[str, Any] | None = None,
        method: str = "POST",
        timeout: float = 8,
    ) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                timeout=timeout, follow_redirects=False, trust_env=False, transport=self.transport
            ) as client:
                response = await client.request(
                    method,
                    self.url + "/api/company-auth/" + path,
                    headers={"Authorization": "Bearer " + token} if token else {},
                    json=body or {},
                )
            if response.status_code in {400, 401, 403, 404, 409, 422, 429, 503}:
                code = (
                    ErrorCode.COMPANY_AUTH_UNAVAILABLE
                    if response.status_code == 503
                    else ErrorCode.AUTH_FAILED
                )
                details: dict[str, Any] = {}
                try:
                    error = response.json().get("error", {})
                    raw = error.get("code")
                    candidate = ErrorCode(raw)
                    if candidate in {
                        ErrorCode.COMPANY_LICENSE_INACTIVE,
                        ErrorCode.COMPANY_SESSION_REVOKED,
                        ErrorCode.LOGIN_LOCKED,
                        ErrorCode.USER_DISABLED,
                        ErrorCode.PASSWORD_TOO_WEAK,
                        ErrorCode.PASSWORD_SAME_AS_OLD,
                        ErrorCode.USERNAME_TAKEN,
                        ErrorCode.FORBIDDEN,
                        ErrorCode.NOT_FOUND,
                        ErrorCode.COMPANY_ACCOUNT_INVALID,
                        ErrorCode.COMPANY_MODEL_UNAVAILABLE,
                        ErrorCode.COMPANY_MODEL_CONFIG_INVALID,
                        ErrorCode.COMPANY_REGISTRATION_LIMIT,
                        ErrorCode.COMPANY_REGISTRATION_UNAVAILABLE,
                        ErrorCode.COMPANY_PHONE_INVALID,
                        ErrorCode.COMPANY_PHONE_CODE_INVALID,
                        ErrorCode.COMPANY_PHONE_TRIAL_USED,
                        ErrorCode.COMPANY_SMS_UNAVAILABLE,
                        ErrorCode.COMPANY_SMS_LIMIT,
                        ErrorCode.CAPTCHA_REQUIRED,
                        ErrorCode.CAPTCHA_FAILED,
                    }:
                        code = candidate
                    if code in {ErrorCode.LOGIN_LOCKED, ErrorCode.COMPANY_REGISTRATION_LIMIT}:
                        details = {
                            k: v
                            for k, v in error.get("details", {}).items()
                            if k in {"minutes", "retry_after_seconds"}
                            and isinstance(v, int)
                            and v >= 0
                        }
                except (ValueError, AttributeError, TypeError):
                    pass
                raise OctopError(
                    code,
                    "company authentication rejected",
                    status=response.status_code,
                    details=details,
                )
            if not response.is_success or len(response.content) > 65536:
                raise OctopError(ErrorCode.COMPANY_AUTH_UNAVAILABLE, "company service unavailable")
            return response.json() if response.content else {}
        except (httpx.HTTPError, ValueError) as exc:
            raise OctopError(
                ErrorCode.COMPANY_AUTH_UNAVAILABLE, "company service unavailable"
            ) from exc

    async def login(self, username: str, password: str) -> tuple[User, str]:
        assert self.users is not None
        device = self.services.secret_repo.get_or_create(
            "company:device", lambda: secrets.token_hex(24).encode()
        ).decode()
        result = await self.request(
            "login",
            body={
                "username": username,
                "password": password,
                "device_id": device,
                "device_name": socket.gethostname()[:100],
            },
        )
        try:
            identity = RemoteIdentity.model_validate(result)
        except ValueError:
            raise OctopError(
                ErrorCode.COMPANY_AUTH_UNAVAILABLE, "invalid company response"
            ) from None
        if identity.kind not in {"owner", "member"} or identity.expires_at <= time.time():
            raise OctopError(ErrorCode.COMPANY_LICENSE_INACTIVE, "software entitlement inactive")
        # One local identity per authority/member. Never attach to a similarly named legacy user.
        local_name = "company_" + digest(self.url + ":" + identity.member_id)[:32]
        async with self.provision_lock:
            row = self.services.user_repo.get_by_username(local_name)
            if row is None:
                permissions = [
                    k for k, v in PERMISSIONS.items() if v.category != "admin" or v.page == "models"
                ]
                user = await self.users.create(
                    username=local_name,
                    password=secrets.token_hex(24) + "a1",
                    role="admin" if identity.kind == "owner" else "user",
                    display_name=identity.display_name,
                    permissions=permissions,
                )
            else:
                existing_user = self.users.get_by_id(row.id)
                if existing_user is None:
                    raise OctopError(ErrorCode.USER_DISABLED, "local member disabled")
                user = existing_user
        ref = new_ulid()
        value = {
            "user_id": user.id,
            "authority": self.url,
            "remote_token": result["session_token"],
            "member_id": identity.member_id,
        }
        self.services.secret_repo.get_or_create(
            "company:binding:" + ref, lambda: json.dumps(value).encode()
        )
        self.services.settings_repo.set("company:active:" + str(user.id), ref)
        self.checked[ref] = (time.monotonic(), identity)
        try:
            await self.models.bootstrap(user.id)
        except OctopError as exc:
            self.services.settings_repo.set("company:model:status:" + str(user.id), exc.code.value)
        return user, ref

    def binding(self, ref: str, user_id: int) -> dict[str, Any]:
        raw = self.services.secret_repo.get("company:binding:" + ref) if ref else None
        value = json.loads(raw) if raw else {}
        if (
            value.get("user_id") != user_id
            or value.get("authority") != self.url
            or not value.get("remote_token")
        ):
            raise OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "company login required")
        return dict(value)

    async def verify(self, ref: str, user_id: int, *, force: bool = False) -> RemoteIdentity:
        binding = self.binding(ref, user_id)
        async with self.locks.setdefault(ref, asyncio.Lock()):
            failed = self.failures.get(ref)
            if not force and failed and time.monotonic() - failed[0] < 3:
                raise OctopError(failed[1], "company verification unavailable", status=failed[2])
            cached = self.checked.get(ref)
            if (
                not force
                and cached
                and time.monotonic() - cached[0] < 60
                and min(cached[1].expires_at, cached[1].session_expires_at) > time.time()
            ):
                return cached[1]
            try:
                value = RemoteIdentity.model_validate(
                    await self.request("inspect", token=binding["remote_token"])
                )
                if (
                    value.member_id != binding["member_id"]
                    or min(value.expires_at, value.session_expires_at) <= time.time()
                ):
                    raise OctopError(
                        ErrorCode.COMPANY_LICENSE_INACTIVE, "software entitlement inactive"
                    )
            except OctopError as exc:
                self.checked.pop(ref, None)
                self.failures[ref] = (time.monotonic(), exc.code, exc.status)
                raise
            except ValueError:
                self.checked.pop(ref, None)
                raise OctopError(
                    ErrorCode.COMPANY_AUTH_UNAVAILABLE, "invalid company response"
                ) from None
            self.failures.pop(ref, None)
            self.checked[ref] = (time.monotonic(), value)
            return value

    def profile(self, user_id: int) -> dict[str, Any]:
        ref = self.services.settings_repo.get("company:active:" + str(user_id)) or ""
        cached = self.checked.get(ref)
        return cached[1].model_dump() if cached else {}

    async def verify_user(self, user_id: int) -> RemoteIdentity:
        ref = self.services.settings_repo.get("company:active:" + str(user_id)) or ""
        return await self.verify(ref, user_id)

    async def manage_members(
        self,
        ref: str,
        user_id: int,
        action: Literal["list", "create", "update", "password"],
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        identity = await self.verify(ref, user_id, force=True)
        if identity.kind != "owner":
            raise OctopError(ErrorCode.FORBIDDEN, "company owner required")
        binding = self.binding(ref, user_id)
        return await self.request("members/" + action, token=binding["remote_token"], body=body)

    async def logout(self, ref: str, user_id: int) -> None:
        binding = self.binding(ref, user_id)
        self.checked.pop(ref, None)
        self.models.clear(user_id)
        # Revoke locally even if the authority is unreachable. Never revive this binding.
        self.services.secret_repo.rotate("company:binding:" + ref, b"{}")
        with contextlib.suppress(OctopError):
            await self.request("logout", token=binding["remote_token"])


def client_for(server: Any) -> CompanyClient | None:
    services = server.services
    if not services or getattr(services.config, "company_auth_mode", "local") != "client":
        return None
    client = services.company_client
    assert isinstance(client, CompanyClient)
    client.users = server.user_manager
    return client
