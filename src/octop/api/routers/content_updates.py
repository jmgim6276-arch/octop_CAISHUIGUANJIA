"""Local customer's updater; company credentials never leave the backend."""

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from octop.api.deps import company_session_reference, current_user, extract_raw_token, get_server
from octop.infra.content.catalog import ContentError, Version
from octop.infra.content.changes import ContentChanges
from octop.infra.content.service import ContentUpdates, client_error, updates_for
from octop.infra.errors import ErrorCode, OctopError

router = APIRouter()


def updates(server: Any = Depends(get_server)) -> ContentUpdates:
    return updates_for(server)


def session(request: Request, server: Any = Depends(get_server)) -> str:
    token = extract_raw_token(authorization=request.headers.get("authorization"))
    if not token:
        raise OctopError(ErrorCode.AUTH_FAILED, "company login required")
    return company_session_reference(server, token)


class InstallBody(BaseModel):
    version: Version


class RestoreBody(InstallBody):
    model_config = {"extra": "forbid"}
    expected_current_version: Version = Field(
        description="Installed version shown when the user confirmed the whole-device restore."
    )


class HistoryReleaseOut(BaseModel):
    version: Version
    size: int
    notes: str


class HistoryOut(BaseModel):
    installed_version: Version | None
    releases: list[HistoryReleaseOut]
    next_before: Version | None


class RestoreOut(BaseModel):
    version: Version
    experts: int
    personal_copies: int
    retained_experts: int
    receipt_pending: bool


@router.get(
    "/content-updates/changes",
    response_model=ContentChanges,
    summary="Preview signed skill, package and expert changes before installation",
    description="Uses the signed-in member's installed version and company session. The requested version must still be available to this account. Does not install or modify any content.",
)
async def changes(
    version: Version,
    response: Response,
    user: Any = Depends(current_user),
    reference: str = Depends(session),
    service: ContentUpdates = Depends(updates),
) -> ContentChanges:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await service.changes(user.id, reference, version)
    except (ContentError, ValueError, OSError) as exc:
        raise client_error(exc) from exc


@router.get(
    "/content-updates/history",
    response_model=HistoryOut,
    summary="List signed older releases still available for this customer",
)
async def history(
    before: Version | None = None,
    user: Any = Depends(current_user),
    reference: str = Depends(session),
    service: ContentUpdates = Depends(updates),
) -> Any:
    try:
        return await service.history(user.id, reference, before)
    except (ContentError, ValueError, OSError) as exc:
        raise client_error(exc) from exc


@router.post(
    "/content-updates/restore",
    response_model=RestoreOut,
    summary="Explicitly restore older company content for all local members while idle",
    description="Rechecks entitlement and target availability. Rejects a changed current version; preserves personal edits, chats and newer-only experts as personal copies.",
)
async def restore(
    body: RestoreBody,
    user: Any = Depends(current_user),
    reference: str = Depends(session),
    service: ContentUpdates = Depends(updates),
) -> Any:
    try:
        return await service.restore(
            user.id, reference, body.version, body.expected_current_version
        )
    except (ContentError, ValueError, OSError) as exc:
        raise client_error(exc) from exc


@router.get("/content-updates", summary="Check company content and this user's installed version")
async def check(
    user: Any = Depends(current_user),
    reference: str = Depends(session),
    service: ContentUpdates = Depends(updates),
) -> Any:
    try:
        return await service.check(user.id, reference)
    except (ContentError, ValueError, OSError) as exc:
        raise client_error(exc) from exc


@router.post("/content-updates/install", summary="Install a verified company release while idle")
async def install(
    body: InstallBody,
    user: Any = Depends(current_user),
    reference: str = Depends(session),
    service: ContentUpdates = Depends(updates),
) -> Any:
    try:
        return await service.install(user.id, reference, body.version)
    except (ContentError, ValueError, OSError) as exc:
        raise client_error(exc) from exc
