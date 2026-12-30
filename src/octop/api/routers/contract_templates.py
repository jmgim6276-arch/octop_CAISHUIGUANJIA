"""Authenticated, private template library."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from octop.api.routers.contracts import _download, service
from octop.infra.contracts.service import MAX_BYTES, ContractService, Record, _error
from octop.infra.contracts.templates import TemplateService

router = APIRouter()


def templates(contracts: ContractService = Depends(service)) -> TemplateService:
    return TemplateService(contracts)


class Occurrence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    paragraph: int = Field(ge=0)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1, max_length=500)


class Variable(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["text", "date", "number", "amount"]
    pending: bool
    required: bool
    occurrences: list[Occurrence] = Field(min_length=1, max_length=1000)


class TemplateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: str = Field(min_length=1, max_length=200)
    contract_type: str = Field(max_length=100)
    version: str = Field(min_length=1, max_length=100)
    variables: list[Variable] = Field(max_length=1000)


class DraftBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: str = Field(min_length=1, max_length=100)
    values: dict[str, str] = Field(max_length=1000)


@router.get("")
def history(svc: TemplateService = Depends(templates)) -> list[Record]:
    return svc.history()


@router.post("/preview")
def preview(file: UploadFile = File(...), svc: TemplateService = Depends(templates)) -> Record:
    return svc.preview(file.filename or "", file.file.read(MAX_BYTES + 1))


@router.post("")
def create(
    file: UploadFile = File(...),
    metadata: str = Form(...),
    svc: TemplateService = Depends(templates),
) -> Record:
    try:
        body = TemplateBody.model_validate_json(metadata)
    except ValidationError as exc:
        raise _error("tplBadSelection") from exc
    return svc.save(body.model_dump(), name=file.filename or "", data=file.file.read(MAX_BYTES + 1))


@router.get("/{key}")
def detail(key: str, svc: TemplateService = Depends(templates)) -> Record:
    return svc.detail(key)


@router.put("/{key}")
def save(key: str, body: TemplateBody, svc: TemplateService = Depends(templates)) -> Record:
    return svc.save(body.model_dump(), key=key)


@router.post("/{key}/draft", response_class=Response)
def draft(key: str, body: DraftBody, svc: TemplateService = Depends(templates)) -> Response:
    return _download(*svc.draft(key, body.version, body.values))


@router.delete("/{key}")
def delete(
    key: str,
    version: str = Query(min_length=1, max_length=100),
    svc: TemplateService = Depends(templates),
) -> dict[str, bool]:
    svc.delete(key, version)
    return {"ok": True}
