"""Thin company authority HTTP surface. Identities and software entitlements only."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from octop.api.common.client_ip import resolve_client_ip
from octop.api.deps import current_user, get_server
from octop.infra.company_accounts.service import CompanyAccounts
from octop.infra.errors import ErrorCode, OctopError

router = APIRouter()
authority_status_router = APIRouter()


@authority_status_router.get("/settings/timezone", summary="Company console display timezone")
async def authority_timezone(
    actor: Any = Depends(current_user), server: Any = Depends(get_server)
) -> dict[str, str]:
    return {"timezone": server.services.config.default_timezone}


@authority_status_router.get("/setup/status", summary="Company account console startup status")
async def authority_status(server: Any = Depends(get_server)) -> dict[str, Any]:
    return {
        "setup_required": False,
        "database_bound": True,
        "database_driver": server.services.config.database.driver,
        "company_auth_mode": "authority",
        "wizard_password_required": False,
        "wizard_password_exists": False,
    }


def service(server: Any = Depends(get_server)) -> CompanyAccounts:
    value = CompanyAccounts(server.services, server.user_manager)
    value.require_authority()
    return value


class MemberOut(BaseModel):
    member_id: str
    user_id: int
    username: str
    display_name: str | None
    kind: Literal["owner", "member"]
    enabled: int
    seat: int | None


class AccountOut(BaseModel):
    account_id: str
    name: str
    contact: str
    enabled: int
    expires_at: int
    active: bool
    seat_count: int
    members: list[MemberOut]
    license_type: Literal["trial", "licensed"]
    trial_expires_at: int | None
    activated_at: int | None


class MemberDraft(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=200)
    display_name: str = Field(default="", max_length=120)


class AccountDraft(MemberDraft):
    name: str = Field(min_length=1, max_length=160)
    contact: str = Field(default="", max_length=200)
    expires_at: int = Field(
        gt=0, description="Software expiry as UTC Unix seconds; shared by all four seats."
    )


class AccountUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    contact: str | None = Field(default=None, max_length=200)
    expires_at: int = Field(gt=0)
    enabled: bool
    activate: bool = False


class RegistrationDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=200)
    contact: str = Field(default="", max_length=200)
    captcha_token: str | None = Field(default=None, max_length=4096)


class RegistrationOut(BaseModel):
    username: str
    expires_at: int = Field(
        description="Fixed trial expiry in UTC Unix seconds, set by the authority."
    )


class RegistrationConfig(BaseModel):
    trial_hours: int
    captcha: dict[str, Any]


@router.get(
    "/company-auth/registration",
    response_model=RegistrationConfig,
    summary="Public trial length and registration captcha configuration",
)
async def registration(svc: CompanyAccounts = Depends(service)) -> Any:
    from octop.infra.company_accounts.registration import registration_config

    return registration_config(svc.services)


@router.post(
    "/company-auth/register",
    response_model=RegistrationOut,
    status_code=201,
    summary="Register an ordinary customer owner with a fixed 24-hour software trial",
)
async def register(
    body: RegistrationDraft, request: Request, svc: CompanyAccounts = Depends(service)
) -> Any:
    from octop.infra.company_accounts.registration import register_trial

    return await register_trial(
        svc.services, svc.users, source=resolve_client_ip(request), **body.model_dump()
    )


class EnabledBody(BaseModel):
    enabled: bool


class PasswordBody(BaseModel):
    new_password: str = Field(min_length=1, max_length=200)


class ChangePasswordBody(PasswordBody):
    old_password: str = Field(min_length=1, max_length=200)


class DeviceOut(BaseModel):
    session_id: str
    member_id: str
    username: str
    device_name: str
    created_at: int
    last_seen: int
    expires_at: int
    revoked_at: int | None


class IdentityOut(BaseModel):
    account_id: str
    account_name: str
    member_id: str
    kind: Literal["owner", "member"]
    username: str
    display_name: str
    expires_at: int
    session_expires_at: int
    session_id: str


class LoginOut(IdentityOut):
    session_token: str


class LoginDraft(MemberDraft):
    device_id: str = Field(min_length=16, max_length=128)
    device_name: str = Field(min_length=1, max_length=100)


def bearer(value: str | None = Header(None, alias="Authorization")) -> str:
    if not value or not value.startswith("Bearer ") or len(value) > 2048:
        raise OctopError(ErrorCode.AUTH_FAILED, "missing company session")
    return value.removeprefix("Bearer ")


@router.get(
    "/company-accounts", response_model=list[AccountOut], summary="List software customer accounts"
)
async def accounts(
    actor: Any = Depends(current_user), svc: CompanyAccounts = Depends(service)
) -> Any:
    return svc.list_accounts(actor)


@router.post(
    "/company-accounts",
    response_model=AccountOut,
    status_code=201,
    summary="Open a customer and its owner seat",
)
async def create(
    body: AccountDraft, actor: Any = Depends(current_user), svc: CompanyAccounts = Depends(service)
) -> Any:
    return await svc.provision(actor, **body.model_dump())


@router.patch(
    "/company-accounts/{account_id}", status_code=204, summary="Renew, enable or disable a customer"
)
async def update(
    account_id: str,
    body: AccountUpdate,
    actor: Any = Depends(current_user),
    svc: CompanyAccounts = Depends(service),
) -> Response:
    svc.update(actor, account_id, **body.model_dump())
    return Response(status_code=204)


@router.post(
    "/company-accounts/{account_id}/members",
    response_model=AccountOut,
    status_code=201,
    summary="Add one of three member seats",
)
async def add_member(
    account_id: str,
    body: MemberDraft,
    actor: Any = Depends(current_user),
    svc: CompanyAccounts = Depends(service),
) -> Any:
    account = svc.repo.account(account_id)
    if not account:
        raise OctopError(ErrorCode.NOT_FOUND, "account not found")
    return await svc.provision(
        actor,
        account_id=account_id,
        name=account["name"],
        contact=account["contact"],
        expires_at=account["expires_at"],
        **body.model_dump(),
    )


@router.patch(
    "/company-accounts/{account_id}/members/{member_id}",
    status_code=204,
    summary="Enable or disable a member seat",
)
async def update_member(
    account_id: str,
    member_id: str,
    body: EnabledBody,
    actor: Any = Depends(current_user),
    svc: CompanyAccounts = Depends(service),
) -> Response:
    svc.set_member_enabled(actor, account_id, member_id, body.enabled)
    return Response(status_code=204)


@router.get(
    "/company-accounts/{account_id}/sessions",
    response_model=list[DeviceOut],
    summary="List revocable device logins",
)
async def sessions(
    account_id: str, actor: Any = Depends(current_user), svc: CompanyAccounts = Depends(service)
) -> Any:
    return svc.sessions(actor, account_id)


@router.delete(
    "/company-accounts/{account_id}/sessions/{session_id}",
    status_code=204,
    summary="Revoke a device login",
)
async def revoke(
    account_id: str,
    session_id: str,
    actor: Any = Depends(current_user),
    svc: CompanyAccounts = Depends(service),
) -> Response:
    svc.revoke(actor, account_id, session_id)
    return Response(status_code=204)


@router.post(
    "/company-auth/login", response_model=LoginOut, summary="Sign in a licensed software member"
)
async def login(body: LoginDraft, svc: CompanyAccounts = Depends(service)) -> Any:
    return await svc.login(body.username, body.password, body.device_id, body.device_name)


@router.post(
    "/company-auth/inspect",
    response_model=IdentityOut,
    summary="Verify membership, expiry and device session online",
)
async def inspect(token: str = Depends(bearer), svc: CompanyAccounts = Depends(service)) -> Any:
    return svc.inspect(token)


@router.post("/company-auth/logout", status_code=204, summary="Revoke the current software session")
async def logout(token: str = Depends(bearer), svc: CompanyAccounts = Depends(service)) -> Response:
    svc.logout(token)
    return Response(status_code=204)


@router.post(
    "/company-auth/password",
    status_code=204,
    summary="Change own company password and invalidate device sessions",
)
async def change_password(
    body: ChangePasswordBody, token: str = Depends(bearer), svc: CompanyAccounts = Depends(service)
) -> Response:
    await svc.change_password(token, body.old_password, body.new_password)
    return Response(status_code=204)


@router.post(
    "/company-accounts/{account_id}/members/{member_id}/password",
    status_code=204,
    summary="Reset a member password within the authorized customer",
)
async def reset_password(
    account_id: str,
    member_id: str,
    body: PasswordBody,
    actor: Any = Depends(current_user),
    svc: CompanyAccounts = Depends(service),
) -> Response:
    await svc.reset_password(actor, account_id, member_id, body.new_password)
    return Response(status_code=204)
