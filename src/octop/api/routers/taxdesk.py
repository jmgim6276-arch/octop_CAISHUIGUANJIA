"""Customer-owned local salary reports and opportunity workbooks."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from octop.api.deps import current_user
from octop.api.routers.customers import archive
from octop.api.routers.tax_advisor import router as advisor_router
from octop.infra.customers.service import CustomerArchive
from octop.infra.opportunities import OpportunityService, template_bytes
from octop.infra.opportunities.workbook import LedgerError
from octop.infra.taxdesk.annual import AnnualPlan, archive_plan, reports

router = APIRouter()
router.include_router(advisor_router)


class SavePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_id: str = Field(min_length=1, max_length=80)
    plan: AnnualPlan


class Follow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(max_length=24)
    note: str = Field(default="", max_length=512)
    next_date: str = Field(default="", max_length=10)
    owner: str = Field(default="", max_length=128)


@router.post("/annual", summary="Compare annual salary and bonus allocation locally")
def estimate(plan: AnnualPlan, user: Any = Depends(current_user)) -> dict[str, Any]:
    try:
        return plan.compute()
    except ValueError as exc:
        raise HTTPException(422, "annual_input") from exc


@router.post(
    "/reports", status_code=201, summary="Recalculate and save a private customer salary report"
)
def save(
    body: SavePlan, user: Any = Depends(current_user), svc: CustomerArchive = Depends(archive)
) -> dict[str, Any]:
    try:
        return archive_plan(svc, user.id, body.customer_id, body.plan)
    except ValueError as exc:
        raise HTTPException(422, "annual_input") from exc


@router.get("/reports", summary="List the current user's archived salary reports")
def history(
    customer_id: str = "",
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> list[dict[str, Any]]:
    return reports(svc, user.id, customer_id)


@router.get(
    "/opportunities/template", summary="Download a blank opportunity and due diligence workbook"
)
def template(user: Any = Depends(current_user)) -> Response:
    return Response(
        template_bytes(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=opportunities.xlsx"},
    )


def scope(
    customer_id: str = "",
    user: Any = Depends(current_user),
    svc: CustomerArchive = Depends(archive),
) -> tuple[OpportunityService, str, str]:
    name = svc.require("customers", user.id, customer_id)["name"] if customer_id else ""
    return OpportunityService(svc.services.paths.customers_dir.parent, user.id), customer_id, name


@router.get(
    "/opportunities", summary="Read local opportunities for one customer or the batch workspace"
)
def opportunities(context: tuple[OpportunityService, str, str] = Depends(scope)) -> dict[str, Any]:
    service, cid, _ = context
    return service.list_items(cid)


@router.post(
    "/opportunities", summary="Scan an authorized workbook without chat uploads or model calls"
)
def scan(
    file: UploadFile,
    authorized: bool = False,
    context: tuple[OpportunityService, str, str] = Depends(scope),
) -> dict[str, Any]:
    service, cid, name = context
    limit = 5 * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, "too_large")
    try:
        return service.scan(data, authorized=authorized, customer_id=cid, customer_name=name)
    except LedgerError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.patch("/opportunities/{item_id}", summary="Record a sales, service or review follow-up")
def follow(
    item_id: str, body: Follow, context: tuple[OpportunityService, str, str] = Depends(scope)
) -> dict[str, Any]:
    service, cid, _ = context
    try:
        return service.follow(item_id, customer_id=cid, **body.model_dump())
    except KeyError as exc:
        raise HTTPException(404, "item_missing") from exc
    except LedgerError as exc:
        raise HTTPException(422, str(exc)) from exc
