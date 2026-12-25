"""Thin company authority HTTP surface. Identities and software entitlements only."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from octop.api.common.client_ip import resolve_client_ip
from octop.api.deps import company_session_reference, current_user, extract_raw_token, get_server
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
    origin: Literal["personal", "company_created", "unknown"] = "unknown"
    member_role: Literal["member", "admin"] = "member"
    member_id: str
    user_id: int
    username: str
    display_name: str | None
    kind: Literal["owner", "member"]
    enabled: int
    seat: int | None


class ActivationRequestOut(BaseModel):
    requested_at: int
    resolved_at: int | None
    requested_by_username: str


class AccountOut(BaseModel):
    model_restoration_task: (
        Literal["retire_old_key", "allocate_key", "review_allowance", "activate_allowance"] | None
    ) = None
    activation_request: ActivationRequestOut | None = None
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
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=200)
    display_name: str = Field(default="", max_length=120)


class AccountDraft(MemberDraft):
    name: str = Field(min_length=1, max_length=160)
    contact: str = Field(default="", max_length=200)
    expires_at: int = Field(
        gt=0, description="Software expiry as UTC Unix seconds; shared by all customer members."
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
    phone: str = Field(min_length=1, max_length=32)
    challenge_id: str = Field(min_length=1, max_length=128)
    sms_code: str = Field(min_length=6, max_length=6)


class PhoneCodeDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phone: str = Field(min_length=1, max_length=32)
    captcha_token: str | None = Field(default=None, max_length=4096)


class InvitationTokenBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: SecretStr = Field(min_length=32, max_length=128, repr=False)


class InvitationPreview(BaseModel):
    state: Literal["invited", "accepted"] = "invited"
    identity_origin: Literal["personal", "company_created"]
    requested_username: str | None
    customer_name: str
    owner_username: str | None
    software_expires_at: int
    invitation_expires_at: int


class InvitedRegistration(RegistrationDraft):
    token: SecretStr = Field(min_length=32, max_length=128, repr=False)


class InvitedRegistrationOut(BaseModel):
    username: str
    user_id: int


@router.post(
    "/company-auth/invitation/preview",
    response_model=InvitationPreview,
    summary="Preview an invitation without consuming it",
)
async def preview_invitation(
    body: InvitationTokenBody, svc: CompanyAccounts = Depends(service)
) -> Any:
    from octop.infra.company_accounts.membership import CompanyMembership

    return CompanyMembership(svc).preview(body.token.get_secret_value())


@router.post(
    "/company-auth/invitation/register",
    response_model=InvitedRegistrationOut,
    status_code=201,
    summary="Register directly into the invited team without a new trial or key",
)
async def register_invitation(
    body: InvitedRegistration, request: Request, svc: CompanyAccounts = Depends(service)
) -> Any:
    from octop.infra.company_accounts.membership import CompanyMembership

    return await CompanyMembership(svc).register_invited(
        token=body.token.get_secret_value(),
        username=body.username,
        password=body.password,
        phone=body.phone,
        challenge_id=body.challenge_id,
        sms_code=body.sms_code,
        source=resolve_client_ip(request),
    )


class PhoneCodeOut(BaseModel):
    challenge_id: str
    expires_in: int
    retry_after: int


class RegistrationSession(BaseModel):
    access_token: str
    token_type: str
    expires_in: int
    user: dict[str, Any]


class RegistrationOut(BaseModel):
    username: str
    expires_at: int = Field(
        description="Fixed trial expiry in UTC Unix seconds, set by the authority."
    )
    login: RegistrationSession | None = None
    login_error: str | None = None


class RegistrationConfig(BaseModel):
    trial_hours: int
    captcha: dict[str, Any]
    phone_required: bool
    sms_available: bool


@router.post(
    "/company-auth/phone-code",
    response_model=PhoneCodeOut,
    summary="Send a single-use registration SMS after captcha verification",
)
async def phone_code(
    body: PhoneCodeDraft, request: Request, svc: CompanyAccounts = Depends(service)
) -> Any:
    from octop.infra.company_accounts.registration import issue_phone_code

    return await issue_phone_code(
        svc.services, svc.users, source=resolve_client_ip(request), **body.model_dump()
    )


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


class RecoveryPasswordBody(PasswordBody):
    evidence: str = Field(min_length=20, max_length=2000)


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
    access: Literal["full", "restricted"] = "full"
    member_role: Literal["member", "admin"] = "member"
    membership_version: int = 0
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
    membership_protocol: int = Field(default=0, ge=0, le=1)
    device_id: str = Field(min_length=16, max_length=128)
    device_name: str = Field(min_length=1, max_length=100)


class ActivityBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active_tasks: int = Field(ge=0, le=100000)
    membership_version: int = Field(ge=0)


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
    summary="Add a customer member sharing the account entitlement",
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
    return await svc.login(
        body.username, body.password, body.device_id, body.device_name, body.membership_protocol
    )


@router.post(
    "/company-auth/inspect",
    response_model=IdentityOut,
    summary="Verify membership, expiry and device session online",
)
async def inspect(token: str = Depends(bearer), svc: CompanyAccounts = Depends(service)) -> Any:
    return svc.inspect(token, allow_restricted=True)


@router.post(
    "/company-auth/tax-advisor", summary="Exchange a verified device session for Tax Advisor"
)
async def advisor_session(
    response: Response, token: str = Depends(bearer), svc: CompanyAccounts = Depends(service)
) -> dict[str, Any]:
    from octop.infra.taxdesk.cloud import exchange

    response.headers["Cache-Control"] = "no-store"
    return await exchange(svc, token)


@router.post(
    "/company-auth/activity", status_code=204, summary="Report current device task activity"
)
async def activity(
    body: ActivityBody, token: str = Depends(bearer), svc: CompanyAccounts = Depends(service)
) -> Response:
    from octop.infra.company_accounts.membership import CompanyMembership

    CompanyMembership(svc).report_activity(token, body.active_tasks, body.membership_version)
    return Response(status_code=204)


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
    body: RecoveryPasswordBody,
    actor: Any = Depends(current_user),
    svc: CompanyAccounts = Depends(service),
) -> Response:
    await svc.reset_password(
        actor, account_id, member_id, body.new_password, evidence=body.evidence
    )
    return Response(status_code=204)


class MemberToggle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    member_id: str = Field(min_length=1, max_length=128)
    enabled: bool


class MemberPassword(BaseModel):
    model_config = ConfigDict(extra="forbid")
    member_id: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=200)


@router.post(
    "/company-auth/members/list",
    response_model=AccountOut,
    summary="List the live device owner's company members",
)
async def device_members(
    token: str = Depends(bearer), svc: CompanyAccounts = Depends(service)
) -> Any:
    return svc.device_members(token)


@router.post(
    "/company-auth/members/create",
    response_model=AccountOut,
    summary="Create a company member who can sign in on another computer",
)
async def device_create_member(
    body: MemberDraft, token: str = Depends(bearer), svc: CompanyAccounts = Depends(service)
) -> Any:
    return await svc.device_add_member(token, **body.model_dump())


@router.post(
    "/company-auth/members/update",
    status_code=204,
    summary="Enable or disable a member of the device owner's customer",
)
async def device_update_member(
    body: MemberToggle, token: str = Depends(bearer), svc: CompanyAccounts = Depends(service)
) -> Response:
    svc.device_set_member(token, **body.model_dump())
    return Response(status_code=204)


@router.post(
    "/company-auth/members/password",
    status_code=204,
    summary="Reset a member password and invalidate its old sessions",
)
async def device_member_password(
    body: MemberPassword, token: str = Depends(bearer), svc: CompanyAccounts = Depends(service)
) -> Response:
    await svc.device_reset_member(token, **body.model_dump())
    return Response(status_code=204)


async def _member_bridge(
    request: Request,
    server: Any,
    actor: Any,
    action: Literal["list", "create", "update", "password"],
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from octop.infra.company_accounts.client import client_for

    client = client_for(server)
    if client is None:
        raise OctopError(ErrorCode.NOT_FOUND, "company client required")
    raw = extract_raw_token(authorization=request.headers.get("authorization")) or ""
    ref = company_session_reference(server, raw)
    return await client.manage_members(ref, actor.id, action, body)


@router.get("/company-members", response_model=AccountOut, summary="This customer's online members")
async def client_members(
    request: Request, actor: Any = Depends(current_user), server: Any = Depends(get_server)
) -> Any:
    return await _member_bridge(request, server, actor, "list")


@router.post(
    "/company-members", response_model=AccountOut, summary="Create a company account member"
)
async def client_add_member(
    body: MemberDraft,
    request: Request,
    actor: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> Any:
    return await _member_bridge(request, server, actor, "create", body.model_dump())


@router.patch("/company-members", status_code=204, summary="Change company member availability")
async def client_update_member(
    body: MemberToggle,
    request: Request,
    actor: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> Response:
    await _member_bridge(request, server, actor, "update", body.model_dump())
    return Response(status_code=204)


@router.post(
    "/company-members/password", status_code=204, summary="Reset a company member password"
)
async def client_reset_member(
    body: MemberPassword,
    request: Request,
    actor: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> Response:
    await _member_bridge(request, server, actor, "password", body.model_dump())
    return Response(status_code=204)
