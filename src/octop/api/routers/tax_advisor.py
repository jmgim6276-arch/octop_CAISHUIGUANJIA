"""Authenticated, local Tax Advisor endpoints for the desktop workbench."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from ipaddress import ip_address
from typing import Any, BinaryIO, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from octop.api.deps import company_session_reference, current_user, extract_raw_token, get_server
from octop.api.routers.customers import archive
from octop.infra.company_accounts.client import client_for
from octop.infra.customers.service import CustomerArchive
from octop.infra.taxdesk import cloud, embedded, runtime
from octop.infra.taxdesk.advisor import Analysis, Calculation, Module, advisor_reports, save_report
from octop.infra.taxdesk.archive import pending_reports


class AdvisorStatus(BaseModel):
    version: str
    native: bool
    native_reason: Literal["not_local", "host_unavailable", "runtime_unavailable"] | None = None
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
    filename: str | None = None
    company: str | None = None
    credit_code: str | None = None
    native_kind: str | None = None
    pending_reason: str | None = None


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
    # Only disclose a coarse recovery reason. Never return host, path or credential values.
    reason: Literal["not_local", "host_unavailable", "runtime_unavailable"] | None = None
    if not _local(request):
        reason = "not_local"
    elif embedded.Host.current() is None:
        reason = "host_unavailable"
    elif not runtime.available("native"):
        reason = "runtime_unavailable"
    return AdvisorStatus(
        version=runtime.VERSION,
        native=reason is None,
        native_reason=reason,
        calculator=runtime.available("calculator"),
        analysis=runtime.available("analysis"),
    )


def _desktop(request: Request) -> embedded.Host:
    host = embedded.Host.current()
    if (
        not _local(request)
        or host is None
        or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
        or not host.matches(request.headers.get("x-kxcz-advisor-host", ""))
    ):
        raise HTTPException(403, "local_only")
    return host


@router.post("/embedded", summary="Control the authenticated desktop's embedded Tax Advisor")
def embedded_advisor(
    body: embedded.Frame,
    host: embedded.Host = Depends(_desktop),
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> dict[str, Any]:
    with _errors():
        info = embedded.update(host, user.id, getattr(user, "username", ""), body, svc)
    return {"ok": True, **(info or {})}


class Link(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lease: UUID


@router.post(
    "/embedded/cloud",
    dependencies=[Depends(_desktop)],
    summary="Connect this native view to its company member",
)
async def cloud_session(
    request: Request,
    body: Link,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    client = client_for(server)
    if not client:
        return {"state": "disabled"}
    raw = extract_raw_token(authorization=request.headers.get("authorization")) or ""
    ref = company_session_reference(server, raw)
    with _errors():
        if not await asyncio.to_thread(embedded.begin_connection, user.id, body.lease):
            return {"state": "busy"}
        grant = None
        try:
            state, grant = await cloud.connect(client, ref, user.id)
        finally:
            delivered = await asyncio.to_thread(embedded.deliver, user.id, body.lease, grant)
    if not delivered:
        raise HTTPException(409, "expired_surface")
    return {"state": state, "expires_at": grant.expires_at if grant else 0}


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


@router.get(
    "/pending",
    response_model=list[Archived],
    response_model_exclude_none=True,
    summary="Reports awaiting customer verification",
)
def pending(
    user: Any = Depends(current_user), svc: CustomerArchive = Depends(archive)
) -> list[dict[str, Any]]:
    with _errors():
        return pending_reports(svc, user.id)


@router.get(
    "/reports",
    response_model=list[Archived],
    response_model_exclude_none=True,
    summary="List private Tax Advisor snapshots",
)
def history(
    customer_id: str = "",
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> list[dict[str, Any]]:
    with _errors():
        return advisor_reports(svc, user.id, customer_id)
