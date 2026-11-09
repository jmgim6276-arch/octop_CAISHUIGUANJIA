"""Local customer's updater; company credentials never leave the backend."""

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from octop.api.deps import company_session_reference, current_user, extract_raw_token, get_server
from octop.infra.content.catalog import ContentError, Version
from octop.infra.content.service import ContentUpdates, client_error
from octop.infra.errors import ErrorCode, OctopError

router = APIRouter()


def updates(server: Any = Depends(get_server)) -> ContentUpdates:
    if not server.services or not server.app_runtime:
        raise OctopError(ErrorCode.SETUP_REQUIRED, "application is not initialized")
    service = getattr(server.app_runtime, "content_updates", None)
    if service is None or service.services is not server.services:
        service = ContentUpdates(server.services, server.app_runtime.agent_registry)
        server.app_runtime.content_updates = service
    return service


def session(request: Request, server: Any = Depends(get_server)) -> str:
    token = extract_raw_token(authorization=request.headers.get("authorization"))
    if not token:
        raise OctopError(ErrorCode.AUTH_FAILED, "company login required")
    return company_session_reference(server, token)


class InstallBody(BaseModel):
    version: Version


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
