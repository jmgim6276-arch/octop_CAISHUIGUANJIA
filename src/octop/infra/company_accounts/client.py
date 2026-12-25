"""Online-only desktop account bridge; remote credentials never enter the browser JWT."""

from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
import socket
import time
from collections.abc import AsyncIterator
from typing import Any, Literal
from urllib.parse import quote, urlsplit

import httpx
from pydantic import BaseModel, Field

from octop import __version__
from octop.infra.company_accounts.access import RESTRICTED_MEMBERSHIP_ACTIONS
from octop.infra.company_accounts.service import digest
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User
from octop.infra.users.manager import UserManager
from octop.infra.users.permissions import PERMISSIONS
from octop.infra.utils.ulid import new_ulid


class RemoteIdentity(BaseModel):
    access: Literal["full", "restricted"] = "full"
    member_role: Literal["member", "admin"] = "member"
    membership_version: int = 0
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
        self._activity_monitor: asyncio.Task[None] | None = None
        from octop.infra.company_accounts.model_client import CompanyModelAccess

        self.models = CompanyModelAccess(self)
        from octop.infra.db.repos.company_usage_queue import UsageQueue

        self.usage_queue = UsageQueue(services.db, self.url)
        self._usage_monitor: asyncio.Task[None] | None = None

    async def request(
        self,
        path: str,
        *,
        token: str = "",
        body: dict[str, Any] | None = None,
        method: str = "POST",
        timeout: float = 8,
    ) -> dict[str, Any]:
        # Registration and login have no bearer token yet, but the new authority
        # must be able to check the installed build before sending a text message.
        headers = {"X-KXCZ-App-Version": __version__}
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            async with httpx.AsyncClient(
                timeout=timeout, follow_redirects=False, trust_env=False, transport=self.transport
            ) as client:
                response = await client.request(
                    method,
                    self.url + "/api/company-auth/" + path,
                    headers=headers,
                    json=body or {},
                )
            if response.status_code in {400, 401, 403, 404, 409, 422, 426, 429, 503}:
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
                        ErrorCode.COMPANY_MEMBERSHIP_INVALID,
                        ErrorCode.COMPANY_CLIENT_UPGRADE_REQUIRED,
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
                "membership_protocol": 1,
            },
        )
        try:
            identity = RemoteIdentity.model_validate(result)
        except ValueError:
            raise OctopError(
                ErrorCode.COMPANY_AUTH_UNAVAILABLE, "invalid company response"
            ) from None
        if identity.session_expires_at <= time.time() or (
            identity.access == "full" and identity.expires_at <= time.time()
        ):
            raise OctopError(ErrorCode.COMPANY_LICENSE_INACTIVE, "software entitlement inactive")
        # One local identity per authority/member. Never attach to a similarly named legacy user.
        local_name = "company_" + digest(self.url + ":" + identity.member_id)[:32]
        async with self.provision_lock:
            row = self.services.user_repo.get_by_username(local_name)
            if row is None:
                user = await self.users.create(
                    username=local_name,
                    password=secrets.token_hex(24) + "a1",
                    role="user",
                    display_name=identity.display_name,
                    permissions=self.local_permissions(identity),
                )
            else:
                existing_user = self.users.get_by_id(row.id)
                if existing_user is None:
                    raise OctopError(ErrorCode.USER_DISABLED, "local member disabled")
                user = existing_user
            await self._sync_local_access(user.id, identity)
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
        if identity.access == "restricted":
            self.models.clear(user.id)
            self.services.settings_repo.set(
                "company:model:status:" + str(user.id), ErrorCode.COMPANY_LICENSE_INACTIVE.value
            )
            return user, ref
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

    async def verify(
        self, ref: str, user_id: int, *, force: bool = False, allow_restricted: bool = False
    ) -> RemoteIdentity:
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
                and cached[1].session_expires_at > time.time()
                and (cached[1].access == "restricted" or cached[1].expires_at > time.time())
            ):
                self._require_access(cached[1], allow_restricted=allow_restricted)
                return cached[1]
            try:
                value = RemoteIdentity.model_validate(
                    await self.request("inspect", token=binding["remote_token"])
                )
                if (
                    value.member_id != binding["member_id"]
                    or value.session_expires_at <= time.time()
                    or (value.access == "full" and value.expires_at <= time.time())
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
            await self._sync_local_access(user_id, value)
            self.checked[ref] = (time.monotonic(), value)
            self._require_access(value, allow_restricted=allow_restricted)
            return value

    @staticmethod
    def local_permissions(identity: RemoteIdentity) -> list[str]:
        permissions = [
            key
            for key, value in PERMISSIONS.items()
            if value.category != "admin" or value.page == "models"
        ]
        if identity.kind == "owner" or identity.member_role == "admin":
            permissions.append("users")
        return permissions

    async def _sync_local_access(self, user_id: int, identity: RemoteIdentity) -> None:
        row = self.services.user_repo.get(user_id)
        if row is None:
            raise OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "local identity unavailable")
        permissions = self.local_permissions(identity)
        # Company management is a scoped capability, never a local superuser role.
        if row.role != "user":
            if self.users is not None:
                await self.users.set_role(row.username, "user")
            else:
                self.services.user_repo.set_role(user_id, "user")
        if set(row.permissions) != set(permissions):
            if self.users is not None:
                await self.users.set_permissions(row.username, permissions)
            else:
                self.services.user_repo.set_permissions(user_id, permissions)

    @staticmethod
    def _require_access(identity: RemoteIdentity, *, allow_restricted: bool) -> None:
        if identity.access == "restricted" and not allow_restricted:
            raise OctopError(ErrorCode.COMPANY_LICENSE_INACTIVE, "software entitlement inactive")

    def profile(self, user_id: int) -> dict[str, Any]:
        ref = self.services.settings_repo.get("company:active:" + str(user_id)) or ""
        cached = self.checked.get(ref)
        return cached[1].model_dump() if cached else {}

    async def verify_user(self, user_id: int) -> RemoteIdentity:
        ref = self.services.settings_repo.get("company:active:" + str(user_id)) or ""
        return await self.verify(ref, user_id)

    async def _report_activity(
        self, user_id: int, active_tasks: int, *, require_full: bool = False
    ) -> None:
        ref = self.services.settings_repo.get("company:active:" + str(user_id)) or ""
        identity = await self.verify(ref, user_id, force=True, allow_restricted=not require_full)
        binding = self.binding(ref, user_id)
        # This endpoint replaces the session's task count. Under the activity
        # lock a single transport retry can send the same snapshot safely.
        # Never replay a model request or retry a rejected authorization.
        for attempt in range(2):
            try:
                await self.request(
                    "activity",
                    token=binding["remote_token"],
                    body={
                        "active_tasks": active_tasks,
                        "membership_version": identity.membership_version,
                    },
                )
                return
            except OctopError as exc:
                if (
                    attempt
                    or not require_full
                    or exc.code != ErrorCode.COMPANY_AUTH_UNAVAILABLE
                    or not isinstance(exc.__cause__, (httpx.TimeoutException, httpx.NetworkError))
                ):
                    raise
                await asyncio.sleep(0.2)

    async def report_activity(self, user_id: int) -> None:
        await self.services.repos.company_task_activity.report_current(
            self.url,
            user_id,
            lambda count: self._report_activity(user_id, count),
        )

    async def report_online_devices(self) -> None:
        for user in self.services.user_repo.list():
            ref = self.services.settings_repo.get("company:active:" + str(user.id))
            if not ref:
                continue
            try:
                await self.report_activity(user.id)
            except OctopError:
                # Failed contact remains unknown at the authority; never send zero
                # on behalf of an unreachable or revoked device session.
                continue

    async def flush_usage(self) -> None:
        if not self.usage_queue.pending_count():
            return
        for _ in range(20):
            batch = self.usage_queue.take(int(time.time()))
            if not batch:
                return
            try:
                reply = await self.request(
                    "model-usage",
                    token=batch.receipt,
                    body={"events": batch.events, "final_count": batch.final_count},
                )
            except OctopError:
                continue
            if reply.get("accepted") is True:
                self.usage_queue.ack(batch)

    def start_activity_monitor(self) -> None:
        if self._activity_monitor is not None and not self._activity_monitor.done():
            return

        async def monitor() -> None:
            while True:
                await self.report_online_devices()
                await asyncio.sleep(30)

        self._activity_monitor = asyncio.create_task(monitor(), name="company-device-activity")

        async def sync_usage() -> None:
            while True:
                with contextlib.suppress(Exception):
                    await self.flush_usage()
                await asyncio.sleep(30)

        self._usage_monitor = asyncio.create_task(sync_usage(), name="company-usage-sync")

    async def stop_activity_monitor(self) -> None:
        sync, self._usage_monitor = self._usage_monitor, None
        if sync:
            sync.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sync
        task, self._activity_monitor = self._activity_monitor, None
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    @contextlib.asynccontextmanager
    async def track_task(self, user_id: int) -> AsyncIterator[None]:
        async with self.services.repos.company_task_activity.track(
            self.url,
            user_id,
            lambda count: self._report_activity(user_id, count, require_full=True),
        ):
            yield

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

    async def manage_membership(
        self, ref: str, user_id: int, body: dict[str, Any]
    ) -> dict[str, Any]:
        await self.verify(
            ref,
            user_id,
            force=True,
            allow_restricted=body.get("action") in RESTRICTED_MEMBERSHIP_ACTIONS,
        )
        binding = self.binding(ref, user_id)
        await self.report_activity(user_id)
        result = await self.request("membership", token=binding["remote_token"], body=body)
        if body.get("action") in {"invite", "create-member"}:
            # Public invitations target the pinned company service, never this device.
            authority = urlsplit(self.url)
            # The /v2 service prefix routes desktop API requests only.
            public_url = (
                authority._replace(path="").geturl() if authority.path == "/v2" else self.url
            )
            result["invitation_url"] = (
                public_url + "/company-invite#token=" + quote(str(result["token"]), safe="")
                if authority.scheme == "https"
                else None
            )
        if (
            body.get("action") in {"transfer", "resume-invitation", "exit", "ownership-accept"}
            and result.get("state") == "completed"
        ):
            self.checked.pop(ref, None)
            self.models.clear(user_id)
            result["reauthenticate"] = True
        return result

    async def logout(self, ref: str, user_id: int) -> None:
        binding = self.binding(ref, user_id)
        self.checked.pop(ref, None)
        self.models.clear(user_id)
        # Revoke locally even if the authority is unreachable. Never revive this binding.
        self.services.secret_repo.rotate("company:binding:" + ref, b"{}")
        if self.services.settings_repo.get("company:active:" + str(user_id)) == ref:
            self.services.settings_repo.delete("company:active:" + str(user_id))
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
