"""Local quote and capacity checks for homogeneous service orders. No files or network."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field

Value = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=4)]
Hours = Annotated[Value, Field(gt=0)]


def _money(n: Decimal) -> str:
    return format(n.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


class OrderCapacity(BaseModel):
    """All unit inputs refer to the same work scope and currency."""

    model_config = ConfigDict(extra="forbid")

    units: int = Field(gt=0, le=1000000, description="同工作量总单数，含已完成的单")
    price: Value = Field(description="本轮每单报价，元")
    work_hours: Hours = Field(description="每单经办小时，复盘时用实耗")
    work_rate: Value = Field(description="经办每小时成本，元")
    review_hours: Hours = Field(description="每单复核小时，复盘时用实耗")
    review_rate: Value = Field(description="复核每小时成本，元")
    other_cost: Value = Field(description="每单其余已知直接成本，含取数等，元")
    review_pool: Value = Field(description="本批开工前可用复核小时，含已完成单消耗")
    work_pool: Value | None = Field(None, description="开工前可用经办小时，未知时省略")
    completed: int = Field(default=0, ge=0, le=1000000, description="按相同实耗已完成单数")
    replacement_rate: Value | None = Field(None, description="已知替补复核人时薪，未报价时省略")

    def compute(self) -> dict[str, Any]:
        left = self.units - self.completed
        review_left = self.review_pool - self.completed * self.review_hours
        work_left = (
            None if self.work_pool is None else self.work_pool - self.completed * self.work_hours
        )
        if left < 0 or review_left < 0 or (work_left is not None and work_left < 0):
            return {"error": "已完成数量或耗时超出原额度，请核对开工前工时和已用工时。"}

        possible = min(left, int(review_left // self.review_hours))
        if work_left is not None:
            possible = min(possible, int(work_left // self.work_hours))
        gap = max(Decimal(0), self.review_hours * left - review_left)
        work = self.work_rate * self.work_hours
        review = self.review_rate * self.review_hours
        cost = work + review + self.other_cost
        margin = self.price - cost
        result = {
            "每单经办费": _money(work),
            "每单复核费": _money(review),
            "每单其他费": _money(self.other_cost),
            "每单已知成本": _money(cost),
            "每单已知余量": _money(margin),
            "整批理论收入": _money(self.units * self.price),
            "整批理论成本": _money(self.units * cost),
            "整批理论余量": _money(self.units * margin),
            "剩余复核小时": str(review_left),
            "全部做完还缺复核小时": str(gap),
            "还能接的单数上限": possible,
            "含已完成的单数上限": self.completed + possible,
            "经办工时总量已核": work_left is not None,
            "口径": "按同价同耗和已知工时测算。余量未扣未知成本。理论金额不构成交付承诺。",
        }
        if self.replacement_rate is not None:
            delta = gap * (self.replacement_rate - self.review_rate)
            result["按缺口替补的价差"] = _money(delta)
            result["替补后整批理论余量"] = _money(margin * self.units - delta)
        return result


def capacity_tool() -> StructuredTool:
    def calculate(**kwargs: Any) -> dict[str, Any]:
        return OrderCapacity(**kwargs).compute()

    return StructuredTool.from_function(
        func=calculate,
        name="check_order_capacity",
        args_schema=OrderCapacity,
        handle_validation_error="核对数量、工时和金额。仅处理同口径非负数字，两岗工时须大于零。",
        description=(
            "财税军师的接单核算。按同一报价和工时计算成本、余量、剩余产能和复核缺口。"
            "用用户给定的数字，不猜缺失工时。改价或首单实测后重新调用。"
            "工时池填开工前总量，已做多少填 completed，切勿先自行扣减。仅本地计算。"
        ),
    )
