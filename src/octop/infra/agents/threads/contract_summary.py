"""Reconcile two quoted price clauses without supplying extra contract terms."""

from __future__ import annotations

import re
from decimal import Decimal

from .business_checks import _PERCENT, _YUAN, _amount, supporting_facts

_ARTICLE = r"第[1-9][0-9]{0,3}条"
_EVENT = r"((?:签约|签订|交付|验收|完工|竣工)(?:时)?(?:付|支付))"
_BASE = re.compile(
    rf"({_ARTICLE})(?:写明|约定|约定为|写|规定|载明|[：:])?不含税(?:价格?|金额)为?{_YUAN}"
)
_RATE = re.compile(rf"按{_PERCENT}(?:测算|计算)")
_TERMS = re.compile(
    rf"({_ARTICLE})(?:却)?(?:写明|写|约定|规定|载明|[：:])?含税(?:总价|金额)为?{_YUAN}[，；]"
    rf"{_EVENT}{_PERCENT}[，、；]{_EVENT}{_PERCENT}(?=[。；]|$)"
)
_EXTRAS = re.compile(
    r"违约|赔偿|担保|履约|利率|条件|附加|补充|退款|返还|保留金|折现|额外|风险|"
    r"逾期|期限|违约金|前提|合格|另行|是否|合法|审查|审核|效力|责任|例外|"
    r"原样|另算|舍入|取整|四舍五入|大写|英文|英语|表格|清单|附件|下载|保存|"
    r"文件|文档|文稿|导出|输出到|解释原因|不要|不可|除外|不提供|不替换|无需|禁止"
)


def check_contract_summary(question: str, text: str) -> str:
    """Only rebuild a complete, unambiguous two-stage calculation request."""
    if not text.strip() or "合同" not in question or not supporting_facts(question):
        return text
    data = re.sub(r"[ \t]", "", question).replace(",", "，").replace(";", "；")
    if _EXTRAS.search(data.replace("不生成文件", "")):
        return text
    bases = _BASE.findall(data)
    prices = _TERMS.findall(data)
    rates = _RATE.findall(data)
    if len(bases) != 1 or len(prices) != 1 or len(rates) != 1:
        return text
    source, price = bases[0]
    target, old, first, share, second, rest = prices[0]
    rate = rates[0]
    if (
        set(re.findall(_ARTICLE, data)) != {source, target}
        or not re.search(r"(?:重算|重新计算)(?:两笔|2笔|各笔)?付款", data)
        or not re.search(rf"{target}(?:的)?替换(?:文字|文本|条款)|替换{target}", data)
        or re.search(rf"(?:按|根据|以){target}|{source}(?:的)?替换|替换{source}", data)
        or len(re.findall(r"替换", data)) != 1
        or len(re.findall(r"重算|重新计算", data)) != 1
    ):
        return text
    base = Decimal(price)
    tax = base * Decimal(rate) / 100
    total = base + tax
    delta = total - Decimal(old)
    if source == target or not delta or not all(map(Decimal, (price, old, share, rest))):
        return text
    a = total * Decimal(share) / 100
    b = total * Decimal(rest) / 100
    terms = f"{first}{share}%（{_amount(a)}），{second}{rest}%（{_amount(b)}）"
    difference = "少列" if delta > 0 else "高出"
    return (
        f"按{source}重算，含税总价为{_amount(total)}，{terms}。\n\n"
        f"**冲突条款**　{target}写明含税总价{old}元，与{source}的计算结果不一致，"
        f"原列金额{difference}{_amount(abs(delta))}。\n\n"
        f"**计算依据**　按给定比例测算，税额为{price}元 × {rate}% = {_amount(tax)}，"
        f"价税合计为{price}元 + {_amount(tax)} = {_amount(total)}。"
        f"两笔付款合计为{_amount(a)} + {_amount(b)} = {_amount(total)}。\n\n"
        f"**{target}替换文字**\n\n> 含税总价{_amount(total)}，{terms}。\n\n"
        f"**下一步**　核对{source}与{target}的价税合计和两笔付款之和，确认原付款节点不变。"
    )
