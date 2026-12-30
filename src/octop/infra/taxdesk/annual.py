"""Use the same validated salary scenario for HTTP and expert tools."""

from __future__ import annotations

from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from octop.infra.annual_engine import calculate_annual
from octop.infra.customers.service import CustomerArchive

REPORT_KIND = "annual_salary"
EXPERTS = {"kxcz-financial-analysis", "kxcz-tax-consultant", "kxcz-solo-company"}


class AnnualPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    year: int = Field(ge=2024, le=2027)
    gross: float = Field(gt=0, le=5_000_000)
    months: int = Field(ge=1, le=12)
    social: float = Field(ge=0, le=5_000_000)
    fund: float = Field(ge=0, le=5_000_000)
    special: float = Field(ge=0, le=5_000_000)
    confirmed: StrictBool = Field(
        description="User confirmed the amounts, monthly deductions and eligibility for separate bonus taxation."
    )

    def compute(self) -> dict[str, Any]:
        if not self.confirmed:
            raise ValueError("confirmation_required")
        return calculate_annual(**self.model_dump(exclude={"year", "confirmed"}))


def annual_tool() -> StructuredTool:
    def calculate(**kwargs: Any) -> dict[str, Any]:
        try:
            plan = AnnualPlan(**kwargs)
            return {"year": plan.year, "result": plan.compute()}
        except ValueError:
            return {"error": "请重新确认年薪总额、发薪月数、每月扣除和全年一次性奖金适用条件。"}

    return StructuredTool.from_function(
        func=calculate,
        name="plan_annual_salary",
        args_schema=AnnualPlan,
        description=(
            "居民个人年薪分配试算。仅适用于符合全年一次性奖金单独计税条件的情形。"
            "先询问年度、全年含奖金税前总额 gross、发薪月数 months、每月个人社保 social、"
            "公积金 fund、专项附加扣除 special（元），不得猜测或默认零。"
            "复述参数并取得用户确认后才传 confirmed=true。只计算，不保存或申报。"
        ),
    )


def archive_plan(archive: CustomerArchive, uid: int, cid: str, plan: AnnualPlan) -> dict[str, Any]:
    archive.require("customers", uid, cid)
    result = plan.compute()
    return archive.repo.save_private_report(
        uid,
        cid,
        {
            "kind": REPORT_KIND,
            "filename": f"{plan.year} 年薪规划",
            "text": "",
            "status": "ready",
            "manual_assignment": True,
            "excluded": True,
            "local_only": True,
            "annual": {"inputs": plan.model_dump(), "result": result},
        },
    )


def reports(archive: CustomerArchive, uid: int, cid: str) -> list[dict[str, Any]]:
    if cid:
        archive.require("customers", uid, cid)
    customers = {c["id"]: c["name"] for c in archive.repo.list_records("customers", uid)}
    links = {
        link["archive_item_id"]: link["customer_id"]
        for link in archive.repo.list_records("links", uid)
        if link["customer_id"] in customers and (not cid or link["customer_id"] == cid)
    }
    return [
        {
            "id": r["id"],
            "created_at": r["created_at"],
            "customer_id": links[r["id"]],
            "name": customers[links[r["id"]]],
            **r["annual"],
        }
        for r in archive.repo.list_records("items", uid)
        if r["id"] in links and r.get("kind") == REPORT_KIND and r.get("annual")
    ]
