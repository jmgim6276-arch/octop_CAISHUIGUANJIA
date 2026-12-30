"""Derive numeric cross-checks for a short, self-contained business request.

Return no inference for an ambiguous scope. Only computed numbers and known
labels enter the guidance; source prose must stay in the user's message.
"""

from __future__ import annotations

import re
from decimal import Decimal

_YUAN = r"([0-9]{1,12}(?:\.[0-9]{1,2})?)元"
_COUNT = r"([1-9][0-9]{0,3}|[一二两三四五六七八九十])"
_PERCENT = r"([0-9]{1,3}(?:\.[0-9]{1,4})?)[%％]"


def _count(num: str) -> int:
    return int(num) if num.isascii() else "〇一二三四五六七八九十".index(num.replace("两", "二"))


def _amount(n: Decimal) -> str:
    return f"{n.normalize():f}元"


def _dedup(text: str) -> str:
    # Require a complete enumeration, a uniform frequency and an explicit
    # number to keep. A repeated identifier is not proof of a double payment.
    counts = re.findall(
        rf"(?<![0-9一二两三四五六七八九十百]){_COUNT}(?:个|组)(?:单据|报销单|发票|凭证)?编号(?:各|均)出现{_COUNT}次",
        text,
    )
    retained = re.findall(rf"每组(?:暂)?(?:保留|留){_COUNT}行", text)
    totals = re.findall(rf"(?<![0-9.])([1-9][0-9]{{0,8}})行[，,](?:金额)?(?:合计|共){_YUAN}", text)
    groups = re.findall(rf"第{_COUNT}组每行{_YUAN}", text)
    if not (
        len(counts) == len(retained) == len(totals) == 1
        and len(groups) == _count(counts[0][0])
        and len(groups) + 1 == len(re.findall(_YUAN, text))
        and [_count(label) for label, _ in groups] == list(range(1, len(groups) + 1))
        and re.search(r"其[余他]编号均?只出现[一1]次", text)
    ):
        return ""
    frequency = _count(counts[0][1])
    kept = _count(retained[0])
    rows, amount = int(totals[0][0]), Decimal(totals[0][1])
    unit_sum = sum((Decimal(value) for _, value in groups), Decimal(0))
    affected = len(groups) * frequency
    if kept >= frequency or affected > rows or unit_sum * frequency > amount:
        return ""
    removed = (frequency - kept) * len(groups)
    excess = (frequency - kept) * unit_sum
    return (
        f"疑似重复仅指多出的{removed}行，金额{_amount(excess)}，"
        f"暂去重后{rows - removed}行、{_amount(amount - excess)}。"
        f"同号共涉及{affected}行，其中含保留行，不能把整组列为多余。"
        f"核对原合计减去暂去重后合计等于{_amount(excess)}。"
    )


def _orders(text: str, *, answer: bool = False) -> str:
    """Reserve non-delivery hours before counting whole orders and deposits."""
    hours = r"([1-9][0-9]{0,4})小时"
    budgets = re.findall(rf"(?:每|本)(周|月|日)可工作{hours}", text)
    overhead = re.findall(rf"其中([\u4e00-\u9fff、]{{1,20}}?)(各)?(?:占|用){hours}", text)
    orders = re.findall(
        rf"本(周|月|日)(?:有|共)([1-9][0-9]{{0,4}})个?新?订单[，,]每单(?:需|耗时|占用){hours}", text
    )
    prices = re.findall(rf"(?:单价|每单收费){_YUAN}", text)
    rates = re.findall(rf"接单(?:即|就|时)收(?:取)?(?:一半|{_PERCENT})([订定]金)", text)
    if not (
        len(budgets) == len(orders) == len(prices) == len(rates) == 1
        and len(overhead) <= 1
        and len(re.findall(r"[0-9]小时", text)) == 2 + len(overhead)
        and len(re.findall(_YUAN, text)) == 1
        and len(re.findall(_PERCENT, text)) == int(bool(rates[0][0]))
        and budgets[0][0] == orders[0][0]
        and re.search("无其他在手|没有其他在手|无在手|无其他订单", text)
        and re.search("最多|上限|正常工时", text)
        and not re.search(
            "不收|另收|外包|加班|交付后|并行|跨期|超额|不占|[不非]接单|不可工作|[0-9]分钟", text
        )
    ):
        return ""
    available = int(budgets[0][1])
    if overhead:
        labels, each, reserved = overhead[0]
        tasks = re.split("[和、与及]", labels)
        if not all(tasks) or (len(tasks) > 1) != bool(each) or len(tasks) != len(set(tasks)):
            return ""
        available -= int(reserved) * len(tasks)
    unit, demand, effort = orders[0]
    rate, term = rates[0]
    if available < 0 or Decimal(rate or "50") > 100:
        return ""
    required = int(demand) * int(effort)
    accepted = min(available // int(effort), int(demand))
    deposit = Decimal(prices[0]) * Decimal(rate or "50") / 100
    if deposit != deposit.quantize(Decimal("0.01")):
        return ""
    if answer:
        remaining = int(demand) - accepted
        if not remaining:
            return ""
        reserved_hours = int(budgets[0][1]) - available
        return (
            f"正常工时内本{unit}最多接{accepted}单，预计收{term}{_amount(deposit * accepted)}。"
            f"其余{remaining}单建议顺延，等新排期确认并接单后再收{term}。\n\n"
            f"- 可交付工时为{budgets[0][1]} − {reserved_hours} = {available}小时。每单需{effort}小时，"
            f"本期安排{accepted}单，占{accepted * int(effort)}小时。\n"
            f"- 全部接下需{demand} × {effort} = {required}小时，缺{required - available}小时。\n"
            f"- 每单{term}为{prices[0]}元 × {rate or '50'}% = {_amount(deposit)}，"
            f"本期合计{accepted} × {_amount(deposit)} = {_amount(deposit * accepted)}。\n\n"
            "下一步先核对客户交期，按可用工时确认本期订单，再与其余客户另约交付时间。"
        )
    return (
        f"本{unit}可交付{available}小时，全接需{required}小时，缺口{max(0, required - available)}小时。"
        f"正常工时接单上限{accepted}单，每单{term}{_amount(deposit)}，"
        f"本{unit}预计收{term}合计{_amount(deposit * accepted)}。"
        f"顺延未接{int(demand) - accepted}单，排期与下一步均不可先收这部分{term}。"
    )


def _capacity(text: str) -> str:
    periods = re.findall(r"(?<![0-9.])([1-9][0-9]{0,5})小时(?:空余|可用|剩余)?(?:产能|工时)", text)
    offers = re.findall(
        rf"每单(?:收费|售价|单价|报价){_YUAN}[、，,]直接成本{_YUAN}[、，,]"
        r"(?:占用?|耗时|需)([1-9][0-9]{0,5})小时",
        text,
    )
    if (
        len(periods) != 1
        or len(offers) != 2
        or len(re.findall(_YUAN, text)) != 4
        or len(re.findall(r"[0-9]小时", text)) != 3
        or not re.search(r"(?:订单|单量|需求)(?:均|都)?充足", text)
        or not re.search("只做一种|只选一种|分别只做|单独做", text)
    ):
        return ""
    hours = int(periods[0])
    totals = []
    margins = []
    parts = []
    for i, (price, cost, duration) in enumerate(offers, 1):
        margin = Decimal(price) - Decimal(cost)
        count = hours // int(duration)
        margins.append(margin)
        totals.append(margin * count)
        parts.append(
            f"第{i}项每单毛利{_amount(margin)}，可接{count}单，总毛利{_amount(totals[-1])}。"
        )
    return (
        f"按原列举顺序，各自占用同一{hours}小时上限，"
        + "".join(parts)
        + f"第1项减第2项，单笔毛利差{_amount(margins[0] - margins[1])}，"
        f"总毛利差{_amount(totals[0] - totals[1])}。按要求的口径比较，勿把总差额称为单次差额。"
    )


def _contract(text: str) -> str:
    # Only a quoted base and an explicit calculation rate. Do not infer
    # tax treatment, rounding policy or additional contractual obligations.
    bases = re.findall(rf"不含税(?:价(?:格)?|金额)(?:为)?{_YUAN}", text)
    amounts = re.findall(rf"(?<!不)含税(?:总价|金额)(?:为)?{_YUAN}", text)
    rates = re.findall(rf"按{_PERCENT}(?:测算|计算)", text)
    stages = re.findall(
        rf"(?:^|[，,。；;、])((?:签约|签订|交付|验收|完工|竣工)(?:时)?(?:付|支付)){_PERCENT}(?=[。；;、，,]|$)",
        text,
    )
    if (
        len(bases) != 1
        or len(amounts) != 1
        or len(rates) != 1
        or len(stages) < 2
        or len({event[:2] for event, _ in stages}) != len(stages)
        or len(re.findall(_YUAN, text)) != 2
        or len(re.findall(_PERCENT, text)) != len(stages) + 1
        or sum(Decimal(ratio) for _, ratio in stages) != 100
        or Decimal(rates[0]) > 100
        or re.search(
            "分摊|扣除|折扣|质保|尾差|垫付|利息|优惠|补贴|减免|折让|发票|开票|账期|工作日|预付|票据|专票|甲方|乙方|付款方|叠加|另加|延期|日内|天内|交货",
            text,
        )
    ):
        return ""
    tax = Decimal(bases[0]) * Decimal(rates[0]) / 100
    total = Decimal(bases[0]) + tax
    payments = [total * Decimal(ratio) / 100 for _, ratio in stages]
    if any(n != n.quantize(Decimal("0.01")) for n in [tax, *payments]):
        return ""
    terms = "，".join(
        f"{event}{ratio}%（{_amount(payment)}）"
        for (event, ratio), payment in zip(stages, payments, strict=True)
    )
    return (
        f"按题设测算税额{_amount(tax)}，重算含税总价减原列含税金额为{_amount(total - Decimal(amounts[0]))}。"
        f"仅核对本次重算的价款与付款节点，可直接写“含税总价{_amount(total)}，{terms}。”"
        "保留原条号及已明确的其他约定。未约定的付款方、天数和开票义务不得写入，付款节点不能改成事后。"
    )


def supporting_facts(question: str) -> str:
    """Give the same verified quantities to the draft and any later reviewer."""
    if len(question) > 1800:
        return ""
    if re.search(r"[0-9][ \t]+[0-9]", question):
        return ""
    text = re.sub(r"[ \t]", "", question)
    if re.search(
        r"更正|修正|调整为|改为|非按|不是|并非|原样|照抄|逐字|原文|[万亿美港日欧]元|"
        r"人民币以外|负数|冲销|作废|不计算|无需计算|不做计算|[0-9],[0-9]|[+−－-][0-9]|"
        r"请勿|不要按|不按|并不是|不是按|不再|无需重算|不重算|不去重|无需去重",
        text,
    ):
        return ""
    if "去重" in text:
        return _dedup(text)
    if "订单" in text and re.search("[订定]金", text):
        return _orders(text)
    if "总毛利" in text:
        return _capacity(text)
    if "含税" in text and re.search("替换|修订|改写", text) and re.search("重算|重新计算", text):
        return _contract(text)
    return ""


def check_order_schedule(question: str, text: str) -> str:
    """Repair a conflicting prepayment recommendation only for a complete capacity calculation."""
    if (
        "订单" not in question
        or "排期" not in question
        or "正常工时" not in question
        or not re.search(r"接单(?:即|就|时)收", question)
        or re.search("对比|比较|多种|例外|如果|假设|两种|方案|原话|代写|草拟", question)
        or not re.search(
            r"(?:可|建议|仍|也|应|要|请)(?:以)?(?:先|提前|预)收(?:取)?(?:该单|这单|此单)?[订定]金|覆盖.{0,10}现金流",
            text,
        )
        or not supporting_facts(question)
    ):
        return text
    return _orders(re.sub(r"[ \t]", "", question), answer=True) or text
