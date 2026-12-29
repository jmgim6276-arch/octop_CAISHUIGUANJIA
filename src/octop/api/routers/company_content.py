"""Company content operator API and entitlement-checked customer downloads."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, Field

from octop.api.deps import current_user, get_server
from octop.infra.content.authority import ContentAuthority
from octop.infra.content.catalog import OPPORTUNITY_PUBLIC, ContentCatalog, ContentError, Version
from octop.infra.content.changes import ItemChange, SignedChanges
from octop.infra.content.publisher import ContentPublisher
from octop.infra.content.release import MAX_ARCHIVE_BYTES, SignedRelease
from octop.infra.errors import ErrorCode, OctopError

router = APIRouter()
logger = logging.getLogger(__name__)


def authority(server: Any = Depends(get_server)) -> ContentAuthority:
    return ContentAuthority(server.services, server.user_manager)


def operator(
    actor: Any = Depends(current_user), service: ContentAuthority = Depends(authority)
) -> ContentPublisher:
    return service.operator(actor)


def licensed_identity(
    authorization: str | None = Header(None), service: ContentAuthority = Depends(authority)
) -> dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise OctopError(ErrorCode.AUTH_FAILED, "company session required")
    return service.customer(authorization[7:].strip())


def customer_target(
    identity: dict[str, Any] = Depends(licensed_identity),
    app_version: Version | None = Header(None, alias="X-KXCZ-App-Version", max_length=32),
    features: str = Header("", alias="X-KXCZ-Content-Features", max_length=256),
) -> dict[str, Any]:
    """Device compatibility narrows distribution, never authenticates the account."""
    return {
        "account_id": identity["account_id"],
        "app_version": app_version,
        "public_lookup": OPPORTUNITY_PUBLIC in {feature.strip() for feature in features.split(",")},
    }


async def run[T](operation: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    try:
        return await asyncio.to_thread(operation, *args, **kwargs)
    except (ContentError, ValueError) as exc:
        logger.info("Company content request rejected: %s", exc)
        raise OctopError(
            ErrorCode.COMPANY_CONTENT_INVALID, "company content operation rejected"
        ) from exc
    except OSError as exc:
        logger.exception("Company content storage failure")
        raise OctopError(
            ErrorCode.COMPANY_CONTENT_STORAGE, "company content storage unavailable"
        ) from exc


class DraftOut(BaseModel):
    id: str
    revision: str
    version: str
    updated_at: int


class ReleaseOut(BaseModel):
    version: str
    status: Literal["test", "stable", "withdrawn"]
    notes: str
    created_at: int
    signature: SignedRelease


class ReceiptOut(BaseModel):
    account_id: str
    member_id: str
    session_id: str
    account_name: str
    username: str
    device_name: str
    version: str
    status: str
    error_code: str
    updated_at: int


class PilotBody(BaseModel):
    account_ids: list[str] = Field(max_length=500)
    sequence: int = Field(ge=0)


class OverviewOut(BaseModel):
    pilots: dict[str, list[str]] = Field(default_factory=dict)
    sequence: int
    channels: dict[str, str | None]
    drafts: list[DraftOut]
    releases: list[ReleaseOut]
    receipts: list[ReceiptOut]


class DraftDetail(DraftOut):
    catalog: ContentCatalog


class PreviewOut(BaseModel):
    version: str
    previous_version: str | None
    skills: int
    packages: int
    experts: int
    items: list[ItemChange]
    added: list[str]
    removed: list[str]
    changed: list[str]
    metadata_changed: bool


class RevisionBody(BaseModel):
    revision: str = Field(min_length=32, max_length=32)


class DraftEdit(RevisionBody):
    catalog: ContentCatalog


class FileEdit(RevisionBody):
    path: str
    text: str = Field(max_length=1_000_000)


class ExpertEdit(RevisionBody):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(max_length=4000)
    icon_name: str = Field(max_length=80)
    packages: list[str]
    skills: list[str]


class TextOut(BaseModel):
    path: str
    text: str
    revision: str


class PublishBody(RevisionBody):
    notes: str = Field(min_length=1, max_length=4000)


class ReceiptBody(BaseModel):
    model_config = {"extra": "forbid"}
    version: str
    status: Literal["downloaded", "installed", "failed", "restored"]
    error_code: Literal[
        "", "network", "integrity", "incompatible", "busy", "install", "personal_conflict"
    ] = ""


class LatestOut(BaseModel):
    sequence: int
    channel: str
    release: ReleaseOut | None


class ReleaseHistoryOut(BaseModel):
    releases: list[ReleaseOut]
    next_before: Version | None


@router.get(
    "/content-admin",
    response_model=OverviewOut,
    summary="List company drafts, releases and device update receipts",
)
async def overview(publisher: ContentPublisher = Depends(operator)) -> Any:
    return await run(publisher.overview)


@router.post(
    "/content-admin/drafts",
    response_model=DraftOut,
    status_code=201,
    summary="Upload a complete content catalog ZIP as a draft",
    description="Requires a company operator JWT. Send application/zip; files, paths, digests and dependencies are checked before saving.",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def import_draft(request: Request, publisher: ContentPublisher = Depends(operator)) -> Any:
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > MAX_ARCHIVE_BYTES:
            raise OctopError(
                ErrorCode.COMPANY_CONTENT_INVALID, "content upload too large", status=413
            )
    return await run(publisher.import_draft, bytes(data))


@router.get(
    "/content-admin/drafts/{draft_id}",
    response_model=DraftDetail,
    summary="Read a draft and its current editor revision",
)
async def draft_detail(draft_id: str, publisher: ContentPublisher = Depends(operator)) -> Any:
    row, catalog, _ = await run(publisher.draft, draft_id)
    return {**row, "catalog": catalog}


@router.put(
    "/content-admin/drafts/{draft_id}",
    response_model=DraftOut,
    summary="Update draft metadata using an editor revision",
)
async def edit_draft(
    draft_id: str, body: DraftEdit, publisher: ContentPublisher = Depends(operator)
) -> Any:
    return await run(
        publisher.edit_draft, draft_id, body.revision, metadata=body.catalog.model_dump()
    )


@router.get(
    "/content-admin/drafts/{draft_id}/preview",
    response_model=PreviewOut,
    summary="Compare draft resources and metadata with the stable release",
)
async def preview(draft_id: str, publisher: ContentPublisher = Depends(operator)) -> Any:
    return await run(publisher.preview, draft_id)


@router.get(
    "/content-admin/drafts/{draft_id}/file",
    response_model=TextOut,
    summary="Read a UTF-8 draft file for editing",
)
async def draft_file(
    draft_id: str, path: str = Query(...), publisher: ContentPublisher = Depends(operator)
) -> Any:
    return await run(publisher.text_file, draft_id, path)


@router.put(
    "/content-admin/drafts/{draft_id}/file",
    response_model=DraftOut,
    summary="Save a draft text file without overwriting a newer editor revision",
)
async def save_file(
    draft_id: str, body: FileEdit, publisher: ContentPublisher = Depends(operator)
) -> Any:
    return await run(
        publisher.edit_draft,
        draft_id,
        body.revision,
        replacements={body.path: body.text.encode("utf-8")},
    )


@router.put(
    "/content-admin/drafts/{draft_id}/experts/{expert_id}",
    response_model=DraftOut,
    summary="Update expert fields and prompt metadata together",
)
async def edit_expert(
    draft_id: str, expert_id: str, body: ExpertEdit, publisher: ContentPublisher = Depends(operator)
) -> Any:
    return await run(
        publisher.edit_expert,
        draft_id,
        body.revision,
        expert_id,
        body.model_dump(exclude={"revision"}),
    )


@router.post(
    "/content-admin/drafts/{draft_id}/publish",
    response_model=ReleaseOut,
    summary="Freeze and sign a new immutable test release",
)
async def publish(
    draft_id: str, body: PublishBody, publisher: ContentPublisher = Depends(operator)
) -> Any:
    return await run(publisher.publish_test, draft_id, body.revision, notes=body.notes)


@router.put("/content-admin/releases/{version}/pilot", status_code=204)
async def set_pilot(
    version: Version,
    body: PilotBody,
    publisher: ContentPublisher = Depends(operator),
    service: ContentAuthority = Depends(authority),
) -> Response:
    for identifier in body.account_ids:
        if not identifier or service.accounts.repo.account(identifier) is None:
            raise OctopError(ErrorCode.COMPANY_CONTENT_INVALID, "unknown pilot account")
    await run(publisher.set_pilot, version, body.account_ids, body.sequence)
    return Response(status_code=204)


@router.post(
    "/content-admin/releases/{version}/{action}",
    status_code=204,
    summary="Promote, withdraw or restore an existing content release",
)
async def transition(
    version: str,
    action: Literal["promote", "withdraw", "restore"],
    publisher: ContentPublisher = Depends(operator),
) -> Response:
    await run(publisher.transition, version, action)
    return Response(status_code=204)


@router.get(
    "/company-content/latest",
    response_model=LatestOut,
    summary="Check stable content using a valid company device session",
    description="Requires the company session token, not a desktop or operator JWT. Revalidates software expiry and revocation on every request.",
)
async def latest(
    response: Response,
    target: dict[str, Any] = Depends(customer_target),
    service: ContentAuthority = Depends(authority),
) -> Any:
    response.headers["Cache-Control"] = "no-store"
    return await run(service.publisher.customer_latest, **target)


@router.get(
    "/company-content/changes",
    response_model=SignedChanges,
    summary="Compare installed company content with this account's current release",
    description="Requires an active company device session. Omit from_version only for a first install. Returns signed item labels and reasons, without resource contents or file paths.",
)
async def changes(
    response: Response,
    version: Version,
    from_version: Version | None = None,
    target: dict[str, Any] = Depends(customer_target),
    service: ContentAuthority = Depends(authority),
) -> SignedChanges:
    response.headers["Cache-Control"] = "no-store"
    return await run(
        service.publisher.customer_changes,
        from_version=from_version,
        version=version,
        **target,
    )


@router.get(
    "/company-content/releases",
    response_model=ReleaseHistoryOut,
    summary="List older stable releases available to this licensed device",
    description="Revalidates entitlement on each request. Excludes test and withdrawn releases; use next_before to continue the bounded history.",
)
async def release_history(
    response: Response,
    before: Version,
    target: dict[str, Any] = Depends(customer_target),
    service: ContentAuthority = Depends(authority),
) -> Any:
    response.headers["Cache-Control"] = "no-store"
    return await run(service.publisher.stable_releases, before, **target)


@router.get(
    "/company-content/release",
    response_model=ReleaseOut,
    summary="Read signed metadata for an available stable release",
    description="Requires a valid company device session. A cached or previously selected withdrawn release is not available for restore.",
)
async def stable_release(
    version: Version,
    response: Response,
    target: dict[str, Any] = Depends(customer_target),
    service: ContentAuthority = Depends(authority),
) -> Any:
    response.headers["Cache-Control"] = "no-store"
    return await run(service.publisher.stable_release, version, **target)


@router.get(
    "/company-content/download",
    summary="Download a stable content archive after entitlement validation",
    responses={200: {"content": {"application/zip": {}}}},
)
async def download(
    version: str,
    target: dict[str, Any] = Depends(customer_target),
    service: ContentAuthority = Depends(authority),
) -> Response:
    data, _ = await run(service.publisher.download, version, **target)
    return Response(data, media_type="application/zip", headers={"Cache-Control": "no-store"})


@router.post(
    "/company-content/receipt",
    status_code=204,
    summary="Report the device content version and bounded update outcome",
)
async def receipt(
    body: ReceiptBody,
    identity: dict[str, Any] = Depends(licensed_identity),
    service: ContentAuthority = Depends(authority),
) -> Response:
    await run(service.publisher.record_receipt, identity, **body.model_dump())
    return Response(status_code=204)
