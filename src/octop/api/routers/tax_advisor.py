"""Authenticated, local Tax Advisor endpoints for the desktop workbench."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from ipaddress import ip_address
from typing import Any, BinaryIO, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from octop.api.deps import current_user
from octop.api.routers.customers import archive
from octop.infra.customers.service import CustomerArchive
from octop.infra.taxdesk import embedded, runtime
from octop.infra.taxdesk.advisor import Analysis, Calculation, Module, advisor_reports, save_report


class AdvisorStatus(BaseModel):
    version: str
    native: bool
    calculator: bool
    analysis: bool


class Scenario(BaseModel):
    id: str
    title: str
    description: str
    category: str
    basis: str
    fields: list[dict[str, Any]]
    recordColumns: list[dict[str, Any]]
    recordLimit: int


class Catalog(BaseModel):
    scenarios: list[Scenario]


class Option(BaseModel):
    value: str
    label: str


class Options(BaseModel):
    industry: list[Option]
    taxpayerType: list[Option]
    enterpriseSize: list[Option]
    region: list[Option]


class Result(BaseModel):
    title: str
    period: str
    summary: str = Field(description="Short preview for user-approved expert handoff")
    reportText: str
    kind: Literal["financial", "invoice", "smart-tax"]
    version: str


class Archived(Result):
    id: str
    name: str
    customer_id: str
    created_at: int


class AnalysisResult(Result):
    ok: bool
    company: str
    report_id: str | None = None


class CalculationResult(Result):
    ok: bool
    rows: list[dict[str, Any]]
    notes: list[str]
    conclusion: str
    basis: str
    detailText: str
    report_id: str | None = None


def _local(request: Request) -> bool:
    try:
        return request.client is not None and ip_address(request.client.host).is_loopback
    except ValueError:
        return False


router = APIRouter(prefix="/advisor", dependencies=[Depends(current_user)])


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except runtime.AdvisorUnavailable as exc:
        detail = str(exc) or "advisor_unavailable"
        raise HTTPException(409 if detail == "expired_surface" else 503, detail) from exc
    except ValueError as exc:
        detail = str(exc) if type(exc) is ValueError else "invalid_input"
        raise HTTPException(413 if detail == "file_too_large" else 422, detail) from exc


@router.get("/status", summary="Check the bundled Tax Advisor components")
def status(request: Request) -> AdvisorStatus:
    return AdvisorStatus(
        version=runtime.VERSION,
        native=_local(request)
        and embedded.Host.current() is not None
        and runtime.available("native"),
        calculator=runtime.available("calculator"),
        analysis=runtime.available("analysis"),
    )


@router.post("/embedded", summary="Control the authenticated desktop's embedded Tax Advisor")
def embedded_advisor(
    request: Request, body: embedded.Frame, user: Any = Depends(current_user)
) -> dict[str, bool]:
    host = embedded.Host.current()
    if (
        not _local(request)
        or host is None
        or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
        or not host.matches(request.headers.get("x-kxcz-advisor-host", ""))
    ):
        raise HTTPException(403, "local_only")
    with _errors():
        embedded.update(host, user.id, getattr(user, "username", ""), body)
    return {"ok": True}


@router.get(
    "/catalog", response_model=Catalog, summary="List original tax scenarios and their fields"
)
def scenarios() -> dict[str, Any]:
    with _errors():
        return runtime.invoke("calculator", {"op": "catalog"})


@router.get("/options", response_model=Options, summary="List business-analysis parameter choices")
def options() -> dict[str, Any]:
    with _errors():
        return runtime.invoke("analysis", {"op": "options"})


@router.post(
    "/calculate",
    response_model=CalculationResult,
    response_model_exclude_none=True,
    summary="Run a confirmed tax scenario and optionally archive it for a customer",
)
def calculate(
    body: Calculation,
    customer_id: str = "",
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> dict[str, Any]:
    if customer_id:
        svc.require("customers", user.id, customer_id)
    with _errors():
        result = body.run()
        return save_report(svc, user.id, customer_id, result) if customer_id else result


def _file(upload: UploadFile | None) -> tuple[str, BinaryIO] | None:
    return (upload.filename or "", upload.file) if upload else None


@router.post(
    "/analyze",
    response_model=AnalysisResult,
    response_model_exclude_none=True,
    summary="Analyze financial statements or purchase and sales invoices locally",
    description="Select one or two files. For invoices, first is purchases and second is sales. "
    "Only supplying customer_id saves a report. Sources are not archived.",
)
def analyze(
    module: Module = Form(),
    industry: str = Form(max_length=64),
    taxpayerType: str = Form("", max_length=64),
    enterpriseSize: str = Form("", max_length=64),
    region: str = Form("", max_length=64),
    confirmed: Literal["true"] = Form(),
    first: UploadFile | None = None,
    second: UploadFile | None = None,
    customer_id: str = Form("", max_length=80),
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> dict[str, Any]:
    if customer_id:
        svc.require("customers", user.id, customer_id)
    with _errors():
        body = Analysis(
            module=module,
            industry=industry,
            taxpayerType=taxpayerType,
            enterpriseSize=enterpriseSize,
            region=region,
            confirmed=confirmed == "true",
        )
        result = body.run(_file(first), _file(second))
        return save_report(svc, user.id, customer_id, result) if customer_id else result


@router.get("/reports", response_model=list[Archived], summary="List private Tax Advisor snapshots")
def history(
    customer_id: str = "",
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> list[dict[str, Any]]:
    return advisor_reports(svc, user.id, customer_id)
