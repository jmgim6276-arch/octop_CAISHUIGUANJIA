"""Typed device-session membership actions and local-client bridge."""

from __future__ import annotations

import asyncio
from html import escape
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from starlette.background import BackgroundTask

from octop.api.common.client_ip import resolve_client_ip
from octop.api.deps import company_session_reference, current_user, extract_raw_token, get_server
from octop.api.routers.company_accounts import (
    InvitationPreview,
    InvitationTokenBody,
    InvitedRegistration,
    InvitedRegistrationOut,
    bearer,
    service,
)
from octop.api.routers.company_program import publisher as program_publisher
from octop.i18n import tr
from octop.infra.company_accounts.client import client_for
from octop.infra.company_accounts.membership import CompanyMembership
from octop.infra.company_accounts.personal_export import prepare_personal_export
from octop.infra.company_accounts.service import CompanyAccounts
from octop.infra.content.catalog import ContentError
from octop.infra.content.program_releases import ProgramPublisher
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.history.service import HistoryArchive
from octop.infra.utils.locale import resolve_request_locale
from octop.infra.utils.user_downloads import is_local_dashboard_request

router = APIRouter()


@router.post(
    "/company-auth/invitation/installer",
    response_model=None,
    summary="Download the universal installer with a valid invitation",
)
async def invitation_installer(
    request: Request,
    token: Annotated[SecretStr, Form(min_length=1, max_length=2048)],
    platform: Annotated[Literal["windows-amd64", "windows-arm64"], Form()],
    svc: CompanyAccounts = Depends(service),
    store: ProgramPublisher = Depends(program_publisher),
) -> FileResponse | HTMLResponse:
    try:
        path, filename = await asyncio.to_thread(
            CompanyMembership(svc).invitation_installer, token.get_secret_value(), platform, store
        )
    except (OctopError, ContentError) as exc:
        error = (
            exc
            if isinstance(exc, OctopError)
            else OctopError(ErrorCode.NOT_FOUND, "installer unavailable")
        )
        if "text/html" not in request.headers.get("accept", ""):
            raise error from None
        locale = resolve_request_locale(request)
        title = escape(tr("invitation_download.failed", locale))
        hint = escape(tr("invitation_download.retry", locale))
        # Never echo form fields, exception details, release paths or invite tokens.
        return HTMLResponse(
            f'<!doctype html><html lang="{locale}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{title}</title></head><body><main><h1>{title}</h1><p>{hint}</p></main></body></html>",
            status_code=error.status,
            headers={
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
            },
        )
    return FileResponse(
        path,
        filename=filename,
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@router.post(
    "/company-members/personal-export/local",
    response_model=None,
    summary="Save own personal records to this computer's Downloads folder",
)
@router.get(
    "/company-members/personal-export",
    response_model=None,
    summary="Download own personal records without requiring an active entitlement",
)
async def personal_export(
    request: Request, actor: Any = Depends(current_user), server: Any = Depends(get_server)
) -> Any:
    local_download = request.method == "POST"
    if local_download and not is_local_dashboard_request(request):
        raise OctopError(
            ErrorCode.LOCAL_DOWNLOAD_UNAVAILABLE, "local export requires this computer"
        )
    client = client_for(server)
    if client is None:
        raise OctopError(ErrorCode.NOT_FOUND, "company client required")
    raw = extract_raw_token(authorization=request.headers.get("authorization")) or ""
    ref = company_session_reference(server, raw)
    await client.verify(ref, actor.id, force=True, allow_restricted=True)
    archive = getattr(server.app_runtime, "history_archive", None)
    if not isinstance(archive, HistoryArchive):
        raise OctopError(ErrorCode.NOT_FOUND, "personal history storage unavailable")
    prepared = await prepare_personal_export(
        server.services,
        archive,
        actor.id,
        resolve_workspace=server.app_runtime.agent_registry.workspace_for_agent,
    )
    try:
        await client.verify(ref, actor.id, force=True, allow_restricted=True)
        if local_download:
            try:
                path = await prepared.save_download_safely()
                return {"filename": path.name, "path": str(path)}
            finally:
                prepared.cleanup()
        return FileResponse(
            prepared.path,
            filename="kxcz-personal-records.zip",
            media_type="application/zip",
            headers={"Cache-Control": "no-store"},
            background=BackgroundTask(prepared.cleanup),
        )
    except BaseException:
        prepared.cleanup()
        raise


class OriginVerification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    origin: Literal["personal", "company_created"]
    evidence: str = Field(min_length=20, max_length=2000)


@router.post(
    "/company-accounts/{account_id}/members/{member_id}/origin",
    status_code=204,
    summary="Record operator-verified provenance for an unresolved legacy identity",
)
async def verify_origin(
    account_id: str,
    member_id: str,
    body: OriginVerification,
    actor: Any = Depends(current_user),
    svc: CompanyAccounts = Depends(service),
) -> Response:
    CompanyMembership(svc).resolve_origin(actor, account_id, member_id, body.origin, body.evidence)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post(
    "/auth/company-invitation/preview",
    response_model=InvitationPreview,
    summary="Preview a company invitation from an unsigned-in client",
)
async def client_invitation_preview(
    body: InvitationTokenBody, response: Response, server: Any = Depends(get_server)
) -> Any:
    response.headers["Cache-Control"] = "no-store"
    client = client_for(server)
    if client is None:
        raise OctopError(ErrorCode.NOT_FOUND, "company client required")
    return await client.request("invitation/preview", body={"token": body.token.get_secret_value()})


@router.post(
    "/auth/company-invitation/register",
    response_model=InvitedRegistrationOut,
    status_code=201,
    summary="Activate an invited identity with its own phone proof and chosen password",
)
async def client_invitation_register(
    body: InvitedRegistration, response: Response, server: Any = Depends(get_server)
) -> Any:
    response.headers["Cache-Control"] = "no-store"
    client = client_for(server)
    if client is None:
        raise OctopError(ErrorCode.NOT_FOUND, "company client required")
    payload = body.model_dump()
    payload["token"] = body.token.get_secret_value()
    return await client.request("invitation/register", body=payload)


class StateAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["state", "members", "invitations", "request-activation"]


class RevokeInvitationAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["revoke-invitation"]
    invite_id: str = Field(min_length=1, max_length=128)


class InviteAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["invite"]
    phone: str = Field(min_length=1, max_length=32, repr=False)


class CreateMemberAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["create-member"]
    phone: str = Field(min_length=1, max_length=32, repr=False)
    username: str = Field(min_length=1, max_length=64)


class AcceptAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["accept"]
    token: SecretStr = Field(min_length=32, max_length=128, repr=False)


class TransferAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["transfer"]
    token: SecretStr = Field(min_length=32, max_length=128, repr=False)
    archive_confirmed: bool = False
    offline_confirmed: bool = False


class PendingInvitationAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["resume-invitation", "cancel-invitation"]
    invite_id: str = Field(min_length=1, max_length=128)
    archive_confirmed: bool = False
    offline_confirmed: bool = False


class ExitAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["exit"]
    change_id: str = Field(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    expected_version: int = Field(ge=0)
    offline_confirmed: bool = False


class RoleAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["role"]
    user_id: int = Field(gt=0)
    role: Literal["member", "admin"]


class EnableAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["enable"]
    user_id: int = Field(gt=0)
    enabled: bool


class OwnershipRequestAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["ownership-request", "password-notice"]
    user_id: int = Field(gt=0)


class OwnershipAcceptAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["ownership-accept"]
    transfer_id: str = Field(min_length=1, max_length=128)


class PhoneAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["phone"]
    phone: str = Field(min_length=1, max_length=32, repr=False)
    challenge_id: str = Field(min_length=1, max_length=128)
    sms_code: SecretStr = Field(min_length=6, max_length=6, repr=False)


MembershipAction = Annotated[
    StateAction
    | RevokeInvitationAction
    | CreateMemberAction
    | InviteAction
    | AcceptAction
    | TransferAction
    | PendingInvitationAction
    | ExitAction
    | RoleAction
    | EnableAction
    | OwnershipRequestAction
    | OwnershipAcceptAction
    | PhoneAction,
    Field(discriminator="action"),
]


@router.post(
    "/company-auth/membership",
    summary="Act on own company membership with a current device session",
)
async def device_membership(
    body: MembershipAction,
    response: Response,
    token: str = Depends(bearer),
    svc: CompanyAccounts = Depends(service),
) -> Any:
    response.headers["Cache-Control"] = "no-store"
    membership = CompanyMembership(svc)
    actor = membership.device_actor(token, action=body.action)
    if isinstance(body, StateAction):
        if body.action == "request-activation":
            return membership.request_activation(actor)
        if body.action == "invitations":
            return {"invitations": membership.invitations(actor)}
        return (
            membership.state(actor)
            if body.action == "state"
            else {"members": membership.members(actor)}
        )
    if isinstance(body, RevokeInvitationAction):
        membership.revoke_invitation(actor, body.invite_id)
        return {"state": "revoked"}
    if isinstance(body, InviteAction):
        return membership.create_invitation(actor, body.phone)
    if isinstance(body, CreateMemberAction):
        return membership.create_invitation(actor, body.phone, requested_username=body.username)
    if isinstance(body, AcceptAction):
        return membership.accept_invitation(actor, body.token.get_secret_value())
    if isinstance(body, TransferAction):
        return membership.transfer(
            actor,
            body.token.get_secret_value(),
            archive_confirmed=body.archive_confirmed,
            offline_confirmed=body.offline_confirmed,
        )
    if isinstance(body, PendingInvitationAction):
        if body.action == "cancel-invitation":
            membership.cancel_invitation(actor, body.invite_id)
            return {"state": "revoked"}
        return membership.transfer(
            actor,
            invite_id=body.invite_id,
            archive_confirmed=body.archive_confirmed,
            offline_confirmed=body.offline_confirmed,
        )
    if isinstance(body, RoleAction):
        membership.set_role(actor, body.user_id, body.role)
        return {"state": "updated"}
    if isinstance(body, EnableAction):
        membership.set_enabled(actor, body.user_id, body.enabled)
        return {"state": "updated"}
    if isinstance(body, OwnershipRequestAction):
        if body.action == "password-notice":
            membership.request_password_notice(actor, body.user_id)
            return {"state": "notified"}
        return membership.request_ownership(actor, body.user_id)
    if isinstance(body, OwnershipAcceptAction):
        membership.accept_ownership(actor, body.transfer_id)
        return {"state": "completed", "reauthenticate": True}
    if isinstance(body, PhoneAction):
        membership.bind_phone(
            actor, body.phone, body.challenge_id, body.sms_code.get_secret_value()
        )
        return {"state": "updated"}
    return membership.exit_team(
        actor,
        change_id=body.change_id,
        expected_version=body.expected_version,
        offline_confirmed=body.offline_confirmed,
    )


@router.post(
    "/company-members/membership", summary="Manage company membership from the installed client"
)
async def client_membership(
    body: MembershipAction,
    request: Request,
    response: Response,
    actor: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> Any:
    response.headers["Cache-Control"] = "no-store"
    client = client_for(server)
    if client is None:
        raise OctopError(ErrorCode.NOT_FOUND, "company client required")
    raw = extract_raw_token(authorization=request.headers.get("authorization")) or ""
    ref = company_session_reference(server, raw)
    payload = body.model_dump()
    if isinstance(body, (AcceptAction, TransferAction)):
        payload["token"] = body.token.get_secret_value()
    if isinstance(body, PhoneAction):
        payload["sms_code"] = body.sms_code.get_secret_value()
    return await client.manage_membership(ref, actor.id, payload)


class VerifiedPasswordReset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64)
    phone: str = Field(min_length=1, max_length=32, repr=False)
    challenge_id: str = Field(min_length=1, max_length=128)
    sms_code: SecretStr = Field(min_length=6, max_length=6, repr=False)
    new_password: SecretStr = Field(min_length=8, max_length=200, repr=False)


@router.post(
    "/company-auth/password-reset",
    status_code=204,
    summary="Reset own password using a verified bound phone",
)
async def verified_password_reset(
    body: VerifiedPasswordReset, request: Request, svc: CompanyAccounts = Depends(service)
) -> Response:
    await CompanyMembership(svc).reset_password(
        username=body.username,
        phone=body.phone,
        challenge_id=body.challenge_id,
        sms_code=body.sms_code.get_secret_value(),
        new_password=body.new_password.get_secret_value(),
        source=resolve_client_ip(request),
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post(
    "/auth/company-password-reset",
    status_code=204,
    summary="Verify phone and reset company password from a client",
)
async def client_password_reset(
    body: VerifiedPasswordReset, server: Any = Depends(get_server)
) -> Response:
    client = client_for(server)
    if client is None:
        raise OctopError(ErrorCode.NOT_FOUND, "company client required")
    payload = body.model_dump()
    payload["sms_code"] = body.sms_code.get_secret_value()
    payload["new_password"] = body.new_password.get_secret_value()
    await client.request("password-reset", body=payload)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
