"""Operator installer releases and licensed client distribution."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Header, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from octop.api.deps import current_user, get_server
from octop.infra.content.authority import ContentAuthority
from octop.infra.content.program_releases import ProgramPublisher, ProgramSignature
from octop.infra.errors import ErrorCode, OctopError

from .company_content import run

router = APIRouter(prefix="/company-program")


def authority(server: Any = Depends(get_server)) -> ContentAuthority:
    return ContentAuthority(server.services, server.user_manager)


def publisher(service: ContentAuthority = Depends(authority)) -> ProgramPublisher:
    return ProgramPublisher(
        service.publisher.root.parent / "company-program-authority", service.publisher.signing_key
    )


def operator(
    actor: Any = Depends(current_user),
    service: ContentAuthority = Depends(authority),
    store: ProgramPublisher = Depends(publisher),
) -> ProgramPublisher:
    service.operator(actor)
    return store


def licensed(
    authorization: str | None = Header(None), service: ContentAuthority = Depends(authority)
) -> dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise OctopError(ErrorCode.AUTH_FAILED, "company session required")
    return service.customer(authorization[7:].strip())


class Transition(BaseModel):
    test_accounts: list[str] = Field(default_factory=list, max_length=100)


class Receipt(BaseModel):
    build: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: Literal["ready", "installed", "failed"]


class ReleasedProgram(BaseModel):
    build: str
    version: str
    platform: Literal["windows-amd64", "windows-arm64"]
    notes: str
    status: Literal["test", "stable", "withdrawn"]
    test_accounts: list[str]
    serial: int
    signature: ProgramSignature


class ProgramSelection(BaseModel):
    release: ReleasedProgram | None


class DeviceOutcome(Receipt):
    account_id: str
    member_id: str
    updated_at: int


class ProgramOverview(BaseModel):
    releases: list[ReleasedProgram]
    receipts: list[DeviceOutcome]


@router.get(
    "/release",
    response_model=ProgramSelection,
    summary="Revalidate a selected program release before installation",
)
async def selected_release(
    build: str,
    identity: dict[str, Any] = Depends(licensed),
    store: ProgramPublisher = Depends(publisher),
) -> Any:
    await run(store.download, build, identity["account_id"])
    state = await run(store.state)
    return {"release": state["releases"][build]}


@router.get(
    "/admin",
    response_model=ProgramOverview,
    summary="List company Windows installer releases and device outcomes",
)
async def overview(store: ProgramPublisher = Depends(operator)) -> Any:
    return {"releases": await run(store.overview), "receipts": await run(store.receipts)}


@router.post(
    "/admin",
    response_model=ReleasedProgram,
    summary="Upload a verified installer as an immutable test release",
)
async def upload(
    file: UploadFile = File(...),
    version: str = Form(...),
    platform: Literal["windows-amd64", "windows-arm64"] = Form(...),
    notes: str = Form(""),
    store: ProgramPublisher = Depends(operator),
) -> Any:
    try:
        return await run(store.stage, file.file, version, platform, notes)
    finally:
        await file.close()


@router.post(
    "/admin/{build}/{action}",
    status_code=204,
    summary="Test, publish or withdraw a company installer",
)
async def transition(
    build: str,
    action: Literal["test", "promote", "withdraw"],
    body: Transition,
    store: ProgramPublisher = Depends(operator),
) -> Response:
    await run(store.transition, build, action, body.test_accounts)
    return Response(status_code=204)


@router.get(
    "/latest",
    response_model=ProgramSelection,
    summary="Read the installer release available to this licensed device",
)
async def latest(
    platform: Literal["windows-amd64", "windows-arm64"],
    response: Response,
    identity: dict[str, Any] = Depends(licensed),
    store: ProgramPublisher = Depends(publisher),
) -> Any:
    response.headers["Cache-Control"] = "no-store"
    return {"release": await run(store.latest, platform, identity["account_id"])}


@router.get(
    "/download", summary="Stream an available installer after online entitlement verification"
)
async def download(
    build: str,
    identity: dict[str, Any] = Depends(licensed),
    store: ProgramPublisher = Depends(publisher),
) -> FileResponse:
    path = await run(store.download, build, identity["account_id"])
    return FileResponse(
        path, media_type="application/octet-stream", headers={"Cache-Control": "no-store"}
    )


@router.post("/receipt", status_code=204, summary="Record a bounded device installer outcome")
async def receipt(
    body: Receipt,
    identity: dict[str, Any] = Depends(licensed),
    store: ProgramPublisher = Depends(publisher),
) -> Response:
    await run(store.receipt, identity, body.build, body.status)
    return Response(status_code=204)
