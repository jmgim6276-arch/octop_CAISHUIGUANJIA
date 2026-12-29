"""Personal customer and independent archive HTTP adapters."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field

from octop.api.deps import current_user, get_server
from octop.infra.customers.history import preview_history
from octop.infra.customers.service import CustomerArchive, payload
from octop.infra.errors import ErrorCode, OctopError


class CustomerRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def checked(request: Request) -> Response:
            try:
                return await handler(request)
            except ValueError as exc:
                raise OctopError(
                    ErrorCode.CUSTOMER_INVALID, "invalid customer operation", status=422
                ) from exc

        return checked


router = APIRouter(route_class=CustomerRoute)


def archive(server: Any = Depends(get_server)) -> CustomerArchive:
    return CustomerArchive(server.services)


class CustomerBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["enterprise", "person", "unknown"] = "unknown"
    aliases: list[str] = Field(default_factory=list, max_length=100)
    tax_id: str = Field(default="", max_length=100)
    industry: str = Field(default="", max_length=200)
    contact: str = Field(default="", max_length=500)
    tags: list[str] = Field(default_factory=list, max_length=100)
    notes: str = Field(default="", max_length=100000)


class Assignment(BaseModel):
    customer_id: str
    excerpt: str = Field(default="", max_length=200000)


class AssociationsBody(BaseModel):
    associations: list[Assignment] = Field(default_factory=list, max_length=100)


class FollowupBody(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    due_date: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    status: Literal["suggested", "pending", "completed"] = "pending"


class SettingsBody(BaseModel):
    model_ref: str = Field(default="", max_length=500)
    paused: bool = False


class ImportBody(BaseModel):
    thread_ids: list[str] = Field(max_length=5000)


class ActionBody(BaseModel):
    action: Literal["pause", "resume", "retry"]


class MergeBody(BaseModel):
    target_id: str


@router.get("/customers", summary="List own customers")
async def customers(
    q: str = "",
    tag: str = "",
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> list[dict[str, Any]]:
    return svc.list_customers(user.id, q, tag)


@router.post("/customers", status_code=201, summary="Create a personal customer")
async def create(
    body: CustomerBody, user: Any = Depends(current_user), svc: CustomerArchive = Depends(archive)
) -> dict[str, Any]:
    return svc.create_customer(user.id, body.model_dump())


@router.get("/customers/{customer_id}", summary="Read own customer record")
async def detail(
    customer_id: str, user: Any = Depends(current_user), svc: CustomerArchive = Depends(archive)
) -> dict[str, Any]:
    return svc.require("customers", user.id, customer_id)


@router.patch("/customers/{customer_id}", summary="Edit customer details and personal notes")
async def edit(
    customer_id: str,
    body: CustomerBody,
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> dict[str, Any]:
    return svc.update_customer(user.id, customer_id, body.model_dump(exclude_unset=True))


@router.delete("/customers/{customer_id}", summary="Move own customer to the 30-day recycle bin")
async def remove(
    customer_id: str, user: Any = Depends(current_user), svc: CustomerArchive = Depends(archive)
) -> dict[str, Any]:
    return svc.change_trash(user.id, "customers", customer_id, False)


@router.post("/customers/{customer_id}/merge", summary="Merge duplicate customer records")
async def merge(
    customer_id: str,
    body: MergeBody,
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> dict[str, Any]:
    return svc.merge(user.id, customer_id, body.target_id)


@router.get(
    "/customers/{customer_id}/items",
    summary="Read customer-specific materials and verbatim excerpts",
)
async def items(
    customer_id: str,
    q: str = "",
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> list[dict[str, Any]]:
    return svc.items(user.id, cid=customer_id, query=q, include_native=True)


@router.get("/customers/{customer_id}/context", summary="Search only the selected customer archive")
async def context(
    customer_id: str,
    q: str = "",
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> dict[str, Any]:
    return svc.context(user.id, customer_id, q)


@router.get("/customer-archive/inbox", summary="List own unassigned materials")
async def inbox(
    q: str = "", user: Any = Depends(current_user), svc: CustomerArchive = Depends(archive)
) -> list[dict[str, Any]]:
    return svc.items(user.id, inbox=True, query=q, include_native=True)


@router.patch(
    "/customer-archive/items/{item_id}/associations",
    summary="Confirm or correct source associations",
)
async def associate(
    item_id: str,
    body: AssociationsBody,
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> dict[str, bool]:
    svc.associate(user.id, item_id, [entry.model_dump() for entry in body.associations])
    return {"ok": True}


@router.post(
    "/customer-archive/items/{item_id}/exclude",
    summary="Exclude a source from automatic assignment",
)
async def exclude(
    item_id: str, user: Any = Depends(current_user), svc: CustomerArchive = Depends(archive)
) -> dict[str, bool]:
    svc.exclude(user.id, item_id)
    return {"ok": True}


@router.get(
    "/customer-archive/items/{item_id}/content", summary="Open an independent original snapshot"
)
def content(
    item_id: str,
    download: bool = False,
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> Response:
    path, row = svc.blob_path(user.id, item_id)
    if row.get("native_report"):
        from octop.infra.taxdesk.archive import download as report_bytes

        return Response(
            report_bytes(svc, user.id, row),
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": "attachment; filename*=utf-8''"
                + quote(row["filename"], safe=""),
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "sandbox",
            },
        )
    active_format = path.suffix.lower() in {".html", ".htm", ".svg", ".xml", ".xhtml"}
    return FileResponse(
        path,
        filename=row.get("filename", path.name),
        content_disposition_type="attachment" if download or active_format else "inline",
        media_type="text/plain" if active_format else None,
        headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"},
    )


@router.get("/customer-archive/followups", summary="List own customer follow-ups")
async def followups(
    user: Any = Depends(current_user), svc: CustomerArchive = Depends(archive)
) -> list[dict[str, Any]]:
    ids = {c["id"] for c in svc.repo.list_records("customers", user.id)}
    return [f for f in svc.repo.list_records("followups", user.id) if f["customer_id"] in ids]


@router.post(
    "/customers/{customer_id}/followups", status_code=201, summary="Create a confirmed follow-up"
)
async def create_followup(
    customer_id: str,
    body: FollowupBody,
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> dict[str, Any]:
    return svc.followup(user.id, customer_id, body.model_dump())


@router.patch(
    "/customer-archive/followups/{followup_id}", summary="Confirm, edit or complete a follow-up"
)
async def edit_followup(
    followup_id: str,
    body: FollowupBody,
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> dict[str, Any]:
    return svc.update_followup(user.id, followup_id, body.model_dump(exclude_unset=True))


@router.get("/customer-archive/trash", summary="List own 30-day recycle bin")
async def trash(
    user: Any = Depends(current_user), svc: CustomerArchive = Depends(archive)
) -> list[dict[str, Any]]:
    return svc.trash(user.id)


@router.get(
    "/customer-archive/items/{item_id}",
    summary="Read own original archive item for manual correction",
)
async def original_item(
    item_id: str, user: Any = Depends(current_user), svc: CustomerArchive = Depends(archive)
) -> dict[str, Any]:
    item = next((r for r in svc.items(user.id, include_native=True) if r["id"] == item_id), None)
    if item is None:
        raise OctopError(ErrorCode.NOT_FOUND, "resource not found", status=404)
    return item


@router.delete(
    "/customer-archive/{kind}/{public_id}", summary="Move an archive resource to the recycle bin"
)
async def delete_resource(
    kind: str,
    public_id: str,
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> dict[str, Any]:
    return svc.change_trash(user.id, kind, public_id, False)


@router.post(
    "/customer-archive/{kind}/{public_id}/restore", summary="Restore an unexpired archive record"
)
async def restore(
    kind: str,
    public_id: str,
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> dict[str, Any]:
    return svc.change_trash(user.id, kind, public_id, True)


@router.get("/customer-archive/settings", summary="Read archive analysis settings")
async def settings(
    initial_model_ref: str = "",
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> dict[str, Any]:
    return svc.enable(user.id, initial_model_ref)


@router.put("/customer-archive/settings", summary="Choose an existing analysis model or pause AI")
async def save_settings(
    body: SettingsBody, user: Any = Depends(current_user), svc: CustomerArchive = Depends(archive)
) -> dict[str, Any]:
    return svc.configure(user.id, body.model_dump())


@router.get("/customer-archive/jobs", summary="List background archive tasks")
async def jobs(
    user: Any = Depends(current_user), svc: CustomerArchive = Depends(archive)
) -> list[dict[str, Any]]:
    return svc.repo.list_records("jobs", user.id)


@router.post("/customer-archive/jobs/{job_id}", summary="Pause, continue or retry a task")
async def job_action(
    job_id: str,
    body: ActionBody,
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> dict[str, Any]:
    row = svc.require("jobs", user.id, job_id)
    return svc.repo.update(
        "jobs",
        user.id,
        job_id,
        {
            **payload(row),
            **(
                {"done": [], "failures": []}
                if body.action == "retry" and row.get("kind") == "history"
                else {}
            ),
        },
        state="paused" if body.action == "pause" else "pending",
        run_after=0,
        attempts=0,
    )


@router.get(
    "/customer-archive/history-preview", summary="Preview conversations before importing history"
)
async def history_preview(
    user: Any = Depends(current_user), server: Any = Depends(get_server)
) -> list[dict[str, Any]]:
    return await preview_history(server, user.id)


@router.post(
    "/customer-archive/history-imports",
    status_code=202,
    summary="Import explicitly selected conversations",
)
async def history_import(
    body: ImportBody, user: Any = Depends(current_user), svc: CustomerArchive = Depends(archive)
) -> dict[str, Any]:
    from octop.infra.utils.ulid import new_ulid

    for tid in body.thread_ids:
        row = svc.services.thread_repo.get(tid)
        if row is None or row.user_id != user.id or row.channel_type != "dashboard":
            raise OctopError(ErrorCode.NOT_FOUND, "resource not found", status=404)
    return svc.schedule(
        user.id,
        f"history:{new_ulid()}",
        "history",
        {"thread_ids": list(dict.fromkeys(body.thread_ids)), "done": [], "failures": []},
        delay=0,
    )
