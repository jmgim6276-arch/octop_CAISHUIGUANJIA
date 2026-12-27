"""Local quote and capacity checks for homogeneous service orders. No files or network."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Annotated, Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field

Value = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=4)]
Hours = Annotated[Value, Field(gt=0)]


def _money(n: Decimal) -> str:
    return format(n.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "zf")


def _hours(n: Decimal) -> str:
    return format(n.normalize(), "zf")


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
        # Hours and rates have up to 12 significant digits each. Multiplying
        # by the order count can exceed Decimal's default 28-digit precision.
        with localcontext(prec=36):
            return self._compute()

    def _compute(self) -> dict[str, Any]:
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
        capacity = self.completed + possible
        deferred = left - possible
        unallocated = review_left - possible * self.review_hours
        gap = max(Decimal(0), self.review_hours * left - review_left)
        work = self.work_rate * self.work_hours
        review = self.review_rate * self.review_hours
        cost = work + review + self.other_cost
        margin = self.price - cost
        result: dict[str, Any] = {
            "总单数": self.units,
            "已完成单数": self.completed,
            "剩余待做单数": left,
            "每单报价": _money(self.price),
            "每单经办费": _money(work),
            "每单复核费": _money(review),
            "每单其他费": _money(self.other_cost),
            "每单已知成本": _money(cost),
            "每单已知余量": _money(margin),
            "整批理论收入": _money(self.units * self.price),
            "整批理论成本": _money(self.units * cost),
            "整批理论余量": _money(self.units * margin),
            "整批所需复核小时": _hours(self.units * self.review_hours),
            "剩余待做所需复核小时": _hours(left * self.review_hours),
            "已耗复核小时": _hours(self.completed * self.review_hours),
            "剩余复核小时": _hours(review_left),
            "排至上限后剩余复核小时": _hours(unallocated),
            "全部做完还缺复核小时": _hours(gap),
            "还能接的单数上限": possible,
            "含已完成的单数上限": capacity,
            "按上限排单所需经办小时": _hours(capacity * self.work_hours),
            "按上限排单所需复核小时": _hours(capacity * self.review_hours),
            "按上限排单的报价": _money(capacity * self.price),
            "按上限排单的已知成本": _money(capacity * cost),
            "按上限排单的已知余量": _money(capacity * margin),
            "暂排不下单数": deferred,
            "暂排不下的对应报价": _money(deferred * self.price),
            "经办工时总量已核": work_left is not None,
            "口径": (
                "同价同耗。按上限排单含已完成单，暂排不下的报价不可当作损失。"
                "余量未扣未知成本。整批按未舍入金额汇总，排期需核实两岗工时。"
            ),
        }
        if deferred:
            result["突破上限再做一单还缺复核小时"] = _hours(
                max(Decimal(0), self.review_hours - unallocated)
            )
        if work_left is not None:
            result["剩余经办小时"] = _hours(work_left)
            result["全部做完还缺经办小时"] = _hours(
                max(Decimal(0), left * self.work_hours - work_left)
            )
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
            "财税军师的接单核算。按同价同耗返回已知成本、余量、两岗工时和排期上限。"
            "少排或延期的报价直接取「暂排不下的对应报价」，不自行推算。"
            "用用户给定的数字，不猜缺失工时。改价或首单实测后重新调用。"
            "工时池填开工前总量，已做多少填 completed，切勿先自行扣减。仅本地计算。"
        ),
    )
