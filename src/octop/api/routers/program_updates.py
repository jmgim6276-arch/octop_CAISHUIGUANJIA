"""Client updater; signed installers are never supplied by the browser."""

import asyncio
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel

from octop.api.deps import current_user, get_server, require_permission
from octop.infra.content.catalog import ContentError
from octop.infra.content.program_releases import ProgramManifest
from octop.infra.content.program_updates import ProgramUpdates, program_updates_for
from octop.infra.content.service import client_error
from octop.infra.errors import ErrorCode, OctopError

from .content_updates import session

router = APIRouter(prefix="/program-updates")


class ProgramStatus(BaseModel):
    phase: Literal["idle", "downloading", "verifying", "ready", "applying", "failed"]
    current_version: str
    desktop: bool
    downloaded: int
    size: int
    release: ProgramManifest | None


def updates(server: Any = Depends(get_server)) -> ProgramUpdates:
    if server.services.config.company_auth_mode != "client":
        raise OctopError(ErrorCode.FORBIDDEN, "company client required")
    return program_updates_for(server)


@router.get(
    "/status", response_model=ProgramStatus, summary="Read background installer download progress"
)
async def status(
    user: Any = Depends(current_user), service: ProgramUpdates = Depends(updates)
) -> Any:
    return await asyncio.to_thread(service.status)


@router.post(
    "/check",
    response_model=ProgramStatus,
    summary="Download a newer signed installer in the background",
)
async def check(
    user: Any = Depends(current_user),
    reference: str = Depends(session),
    service: ProgramUpdates = Depends(updates),
) -> Any:
    try:
        return await service.check(user.id, reference)
    except httpx.HTTPError as exc:
        raise OctopError(
            ErrorCode.COMPANY_AUTH_UNAVAILABLE, "company program service unavailable"
        ) from exc
    except (ContentError, ValueError, OSError) as exc:
        raise client_error(exc) from exc


@router.post(
    "/apply",
    status_code=202,
    summary="Reserve the idle desktop and request verified installer restart",
)
async def apply(
    user: Any = Depends(require_permission("update")),
    reference: str = Depends(session),
    service: ProgramUpdates = Depends(updates),
) -> Response:
    try:
        await service.apply(user.id, reference)
    except httpx.HTTPError as exc:
        raise OctopError(
            ErrorCode.COMPANY_AUTH_UNAVAILABLE, "company program service unavailable"
        ) from exc
    except (ContentError, ValueError, OSError) as exc:
        raise client_error(exc) from exc
    return Response(status_code=202)
