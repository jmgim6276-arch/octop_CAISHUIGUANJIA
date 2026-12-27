"""Render a standard homogeneous order decision from one validated local calculation."""

from __future__ import annotations

import re
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from octop.infra.agents.threads.advisory_turn import checked_order, order_input_conflict
from octop.infra.agents.threads.user_request import plain_text_task, user_request_text

_SPECIAL = re.compile(
    r"按原|照抄|只回|只写|只给|压成|一句|字内|字以|模板|原话|原文|润色|解释|假设另|"
    r"折扣|优惠|替补价|税率|含税|提成|提价多少|最低价|保本|阶梯|至少赚|返点|目标|"
    r"列出|分成|对比|比较|方案|表格|图示|清单|英文|翻译|格式|文件|附件|[<>\x60]"
)
_READ = {"read_file", "ls", "glob", "check_order_capacity"}


def _n(value: Any) -> str:
    return format(Decimal(value).normalize(), "f")


def _terms(v: dict[str, Any]) -> str:
    return (
        f"每单报价{_n(v['每单报价'])}元，已知成本{_n(v['每单已知成本'])}元，"
        f"余{_n(v['每单已知余量'])}元。{v['总单数']}单全做理论余量{_n(v['整批理论余量'])}元，"
        "余量只扣了已知成本。"
    )


def _two_audiences(v: dict[str, Any], question: str) -> str:
    help_offered = bool(re.search(r"帮忙|配合|协助|分担", question))
    timing = "本月" if "本月" in question else "这次"
    external = f"按现在能安排的复核时间，{timing}没法承诺全部交齐。"
    if help_offered:
        external += "如果您这边方便，咱们先用一份样例核一下，看看一起备资料能省下哪一步。"
    external += "如果时间和数量都不能调整，复核人手又补不上，这批我们就先不接，免得耽误您。"
    return (
        external
        + "\n\n内部底线｜"
        + _terms(v)
        + f"仅按复核时间，最多排{v['含已完成的单数上限']}单，"
        f"全做还缺{v['全部做完还缺复核小时']}小时复核。"
        "试单也占名额，经办时间和其他成本要另核。只省经办时间不能增加复核能力。"
        "不预支加班，缺口未补齐就不接限期整批。"
    )


def _schedule(v: dict[str, Any]) -> str:
    done = v["已完成单数"]
    possible = v["还能接的单数上限"]
    capacity = v["含已完成的单数上限"]
    opening = (
        f"先暂停扩量。已完成{done}单，按实耗最多再排{possible}单，含已完成共{capacity}单。"
        if done
        else f"建议先试做一单，暂不承诺整批。按现有复核时间，最多排{capacity}单，试单也算在内。"
    )
    work_needed = _n(v["经办小时"] * possible)
    lead = f"剩余的{v['剩余待做单数']}单需要{v['剩余待做所需复核小时']}小时复核。" if done else ""
    step = (
        f"先确认经办还能安排{work_needed}小时，再决定是否排满。"
        if possible
        else "现有时间不够再排一单，先补齐复核时间。"
    )
    follow = (
        "接单标准｜用实耗重算每单余量，留足返工和管理等未统计成本。"
        "再把各岗剩余时间分别除以每单实耗，向下取整，取最小值。余量不够就重谈价格或范围，"
        "工时不够就分批或暂不接。"
        if done
        else "先让客户选最急的一单，做完分别记录经办和复核耗时，再定余下批次。"
        "若客户要求一次交齐，先核实同等资质的复核人能否补足缺口。补不上就不接整批。"
    )
    return (
        opening
        + "经办时间还没核实，这只是上限。\n\n"
        + _terms(v)
        + "沟通、返工等未统计费用还要核实，不能把余量当净利润。\n\n"
        "| 每单已知成本 | 算法 | 金额（元） |\n| --- | --- | ---: |\n"
        f"| 经办 | {_n(v['经办小时'])}小时 × {_n(v['经办时薪'])}元 | {_n(v['每单经办费'])} |\n"
        f"| 复核 | {_n(v['复核小时'])}小时 × {_n(v['复核时薪'])}元 | {_n(v['每单复核费'])} |\n"
        f"| 其他直接费用 | 按每单计一次 | {_n(v['每单其他费'])} |\n\n"
        f"复核时间原有{_n(v['复核总池'])}小时，已用{v['已耗复核小时']}小时，"
        f"剩{v['剩余复核小时']}小时。"
        + lead
        + f"整批共需{v['整批所需复核小时']}小时，还缺{v['全部做完还缺复核小时']}小时。"
        f"排至上限后剩{v['排至上限后剩余复核小时']}小时，"
        f"再加一单还差{v['突破上限再做一单还缺复核小时']}小时。\n\n"
        f"按上限排{capacity}单，合计报价{_n(v['按上限排单的报价'])}元，已知余量{_n(v['按上限排单的已知余量'])}元。"
        f"暂排不下的{v['暂排不下单数']}单对应报价{_n(v['暂排不下的对应报价'])}元，不能算成损失。"
        + step
        + "\n\n"
        + follow
    )


def _local_plans(events: Sequence[BaseMessage]) -> bool:
    """Allow only paired private checklist updates alongside a checked calculation."""
    calls: set[str] = set()
    receipts: set[str] = set()
    for msg in events:
        if isinstance(msg, AIMessage):
            if msg.invalid_tool_calls:
                return False
            for call in msg.tool_calls:
                cid = call.get("id")
                if call["name"] == "write_todos":
                    if not cid or cid in calls or not isinstance(call["args"].get("todos"), list):
                        return False
                    calls.add(cid)
                elif call["name"] not in _READ:
                    return False
        elif isinstance(msg, ToolMessage) and msg.name == "write_todos":
            if (
                msg.tool_call_id not in calls
                or msg.tool_call_id in receipts
                or msg.artifact is not None
            ):
                return False
            receipts.add(msg.tool_call_id)
    return calls == receipts


def order_decision(messages: Sequence[BaseMessage]) -> str:
    """Only routine capacity-limited orders with unconfirmed handling time.

    Preserve bespoke assignments, alternate scenarios, mixed receipts, edits and
    completed tool deliveries. Never use a previous turn's tool for a new answer.
    """
    if not messages or not isinstance(messages[-1], ToolMessage):
        return ""
    for i in range(len(messages) - 1, -1, -1):
        event = messages[i]
        if isinstance(event, HumanMessage):
            break
        if isinstance(event, ToolMessage) and (
            (event.name not in _READ and event.name != "write_todos")
            or event.status != "success"
            or (isinstance(event.artifact, dict) and event.artifact.get("kxcz_deliverables"))
        ):
            return ""
    else:
        return ""
    if not isinstance(event, HumanMessage):
        return ""
    q = user_request_text(event)
    if (
        not plain_text_task(event, q)
        or _SPECIAL.search(q)
        or re.search(
            r"(?:另外|还要|同时|并且|以及|并给|顺便|附上|再给)|(?:不|无需|别|禁止).{0,4}(?:给|发|写|拟)微信|只要|仅需|建议书|合同|律师"
            r"|(?:不|无需|别|禁止|勿)[^，。！？\n]{0,8}(?:内部|底线|成本)",
            q,
        )
    ):
        return ""
    outward = bool(
        re.search(r"(?:一条|一段|一封)[^，。]{0,15}微信.{0,24}内部.{0,6}(?:判断|底线)", q)
    )
    plan = bool(
        re.search(
            r"该怎么接|怎么接单|该不该接|这批能接吗|接单建议|接单判断标准|如何排单|是否接单", q
        )
    )
    if not (outward or plan):
        return ""
    events = messages[i + 1 :]
    if re.search(r"待办|任务清单|列计划|写计划|任务列表|更新计划", q) or not _local_plans(events):
        return ""
    v = checked_order(events)
    if (
        not v
        or order_input_conflict(q, v)
        or v["经办工时总量已核"]
        or v["全部做完还缺复核小时"] == "0"
        or "按缺口替补的价差" in v
        or Decimal(v["每单已知余量"]) <= 0
        or not v["含已完成的单数上限"]
    ):
        return ""
    if outward:
        return _two_audiences(v, q) if not v["已完成单数"] else ""
    return _schedule(v)
