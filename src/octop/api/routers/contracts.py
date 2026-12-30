"""Local DOCX reviews. The client sends decisions, never anchors or target paths."""

from __future__ import annotations

from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from octop.api.deps import current_user, get_server
from octop.infra.contracts.dialogs import DialogService
from octop.infra.contracts.scan import sample_docx
from octop.infra.contracts.service import MAX_BYTES, ContractService, Record

router = APIRouter()
Stance = Literal["甲方", "乙方", "中立"]
Mode = Literal["all", "general", "tax"]


def service(
    response: Response, user: Any = Depends(current_user), server: Any = Depends(get_server)
) -> ContractService:
    response.headers["Cache-Control"] = "private, no-store"
    return ContractService(server.services, user.id)


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=100)
    status: Literal["pending", "accepted", "ignored"]
    replacement: str = Field(max_length=4000)


class Decisions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(min_length=1, max_length=100)
    changes: list[Change] = Field(min_length=1, max_length=500)


def _download(filename: str, data: bytes) -> Response:
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("")
def history(svc: ContractService = Depends(service)) -> list[Record]:
    return svc.history()


@router.post("")
def upload(
    file: UploadFile = File(...),
    stage_only: bool = Form(False),
    stance: Stance = Form("中立"),
    mode: Mode = Form("all"),
    customer_id: str = Form("", max_length=100),
    svc: ContractService = Depends(service),
) -> Record:
    return svc.create(
        file.filename or "",
        file.file.read(MAX_BYTES + 1),
        stance,
        mode,
        customer_id,
        stage_only=stage_only,
    )


@router.post("/sample")
def sample(
    stance: Stance = Form("中立"),
    mode: Mode = Form("all"),
    customer_id: str = Form("", max_length=100),
    svc: ContractService = Depends(service),
) -> Record:
    return svc.create("设备采购合同（虚构样本）.docx", sample_docx(), stance, mode, customer_id)


class DialogTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=5000)
    reply: Literal["confirm", "needFile", "guide", "otherTask"]
    template_id: str | None = Field(default=None, pattern=r"^[0-9A-HJKMNP-TV-Z]{26}$")
    file: str | None = Field(default=None, max_length=255, pattern=r"^[^/\\\x00-\x1f]*$")
    customer_id: str = Field(max_length=100)
    stance: Stance
    mode: Mode


class DialogRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    record_id: str = Field(min_length=1, max_length=100)


def dialogs(svc: ContractService = Depends(service)) -> DialogService:
    return DialogService(svc)


@router.get("/dialogs")
def dialog_history(svc: DialogService = Depends(dialogs)) -> list[Record]:
    return svc.history()


@router.post("/dialogs")
def create_dialog(body: DialogTurn, svc: DialogService = Depends(dialogs)) -> Record:
    return svc.add_turn(body.model_dump())


@router.post("/dialogs/{key}/turns")
def append_turn(key: str, body: DialogTurn, svc: DialogService = Depends(dialogs)) -> Record:
    return svc.add_turn(body.model_dump(), key)


@router.put("/dialogs/{key}/record")
def bind_record(key: str, body: DialogRecord, svc: DialogService = Depends(dialogs)) -> Record:
    return svc.bind(key, body.record_id)


@router.delete("/dialogs/{key}")
def delete_dialog(key: str, svc: DialogService = Depends(dialogs)) -> dict[str, bool]:
    svc.delete(key)
    return {"ok": True}


class StartScan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(min_length=1, max_length=100)
    stance: Stance
    mode: Mode


class ManualEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(min_length=1, max_length=100)
    paragraph: int = Field(ge=0)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1, max_length=4000)
    replacement: str = Field(min_length=1, max_length=4000)


@router.post("/{key}/scan")
def scan_uploaded(key: str, body: StartScan, svc: ContractService = Depends(service)) -> Record:
    return svc.scan_uploaded(key, body.version, body.stance, body.mode)


@router.post("/{key}/manual")
def add_manual_revision(
    key: str, body: ManualEdit, svc: ContractService = Depends(service)
) -> Record:
    return svc.manual(key, body.version, body.model_dump(exclude={"version"}))


def _html(data: bytes) -> Response:
    return Response(
        data,
        media_type="text/html",
        headers={
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline';base-uri 'none';form-action 'none'; sandbox",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{key}/report", response_class=Response)
def internal_report(
    key: str,
    version: str = Query(min_length=1, max_length=100),
    svc: ContractService = Depends(service),
) -> Response:
    return _html(svc.report(key, version, internal=True))


@router.get("/{key}/counterparty", response_class=Response)
def discussion_copy(
    key: str,
    version: str = Query(min_length=1, max_length=100),
    svc: ContractService = Depends(service),
) -> Response:
    return _html(svc.report(key, version, internal=False))


@router.get("/{key}")
def detail(key: str, svc: ContractService = Depends(service)) -> Record:
    return svc.detail(key)


@router.put("/{key}/decisions")
def decide(key: str, body: Decisions, svc: ContractService = Depends(service)) -> Record:
    return svc.decide(key, body.version, [change.model_dump() for change in body.changes])


@router.get("/{key}/original")
def original(key: str, svc: ContractService = Depends(service)) -> Response:
    return _download(*svc.original(key))


@router.get("/{key}/revised")
def revised(
    key: str,
    version: str = Query(min_length=1, max_length=100),
    svc: ContractService = Depends(service),
) -> Response:
    return _download(*svc.revised(key, version))


@router.delete("/{key}")
def delete(key: str, svc: ContractService = Depends(service)) -> dict[str, bool]:
    svc.delete(key)
    return {"ok": True}
