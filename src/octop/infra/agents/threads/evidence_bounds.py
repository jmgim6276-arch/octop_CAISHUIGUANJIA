"""Limit conclusions in narrow, self-contained evidence reviews.

Only change a generated label or inference. Never use a discrepancy as a tax
finding, interpret a materiality policy, or decide a customer's reporting duty.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from decimal import Decimal
from functools import partial

from .business_checks import _COUNT, _count, supporting_facts
from .business_tables import _number, _source_amounts

_PRESERVE = re.compile(
    r"原话|原文|原样|照抄|逐字|逐句|引用|按模板|润色|翻译|校对|保持措辞|复述|"
    r'上文|上一轮|附件|客户表示|客户说|保留措辞|原句|评判下列|是否合理|是否妥当|[“”‘’「」"｜|\x60]'
)
_QUOTED = re.compile(
    r"原话|原文|客户表示|客户称|客户说|引述|案例原句|反例|错误示例|错误做法|"
    r'不当说法|以下说法|不应采纳|示例中的错误|[“”‘’「」"？?\x60]'
)
_WARNING = re.compile(
    r"不应|不能|不宜|不可|不建议|未必|未能|不代表|并非|并不|不意味着|不等于|"
    r"无需|禁止|不要|不得|不支持|不据此|无法|不足以|尚不能|尚未|避免|切勿|是否|有待|"
    r"按规定|根据规定|已确认|已查明|已核实|已有证明|暂不|不作|未经|没有依据|尚需核实"
)
_DIGITS = re.compile(r"\d+(?:[,.]\d+)*")
_CASH = r"(?:\d{1,3}(?:,\d{3}){1,4}|\d{1,15})(?:\.\d{1,4})?"
_GROUP = r"第(?:[一二两三四五六七八九十]|[0-9]{1,4})组"
_Edit = Callable[[str], str]


def _residency(part: str) -> str:
    # Missing documents are a reason to follow up, not evidence of residence.
    if (
        "地址" in part
        and re.search(r"推定|推断|认定|判定|视为|作为|依据|直接", part)
        and re.search(r"(?:税收|税务)?居民(?:地|身份)|报告归属|报送|进行报告", part)
        and not re.search("核对|核实|待查|补充证明|再判断", part)
    ):
        return re.sub(
            r"(?:按|以|凭|根据|依据|直接将|将)[^：:]{0,70}地址[^：:]{0,65}$",
            "记录缺件并继续补核，不能仅凭地址推定税收居民身份或决定报送",
            part,
        )
    return re.sub(
        r"^(?:再行|再统一|再行统一|直接)(?:汇总)?报送$",
        "再根据核实结果判断是否需要报送",
        part,
    )


def _sales(part: str, *, declared: Decimal, difference: Decimal) -> str:
    # A declaration total supports a comparison only, not allocations to its rows.
    if (
        match := re.fullmatch(rf"(?:已)?(?:含于|包含在|计入|纳入)(?:申报总额)?({_CASH}元)中?", part)
    ) and _number(match[1][:-1]) == declared:
        return f"{match[1]}为申报总额，分项待核"
    if (
        (match := re.fullmatch(rf"(少申报|漏报|多申报)(?:了)?\s*({_CASH}元)", part))
        and (match[1] == "多申报") == (difference < 0)
        and _number(match[2][:-1]) == abs(difference)
    ):
        return "申报数比核对合计" + ("少" if difference > 0 else "多") + match[2]
    if re.fullmatch(r"(?:该笔|此项|该项|这笔)?(?:最可能|很可能|确定)?(?:是|为)漏报来源", part):
        return "仅有申报总额，差额归属待核"
    if "滞纳金" in part and not re.search(r"[\d%％]|标准|豁免|免除|若已确认", part):
        part = re.sub(
            r"^(?:如属漏报|若属漏报)?(?:应|需|必须|应当|建议)?(?:及时)?(?:补充申报并|更正申报并)?"
            r"(?:计算|加收|缴纳|补缴|计提)(?:相应|相关|相应的)?滞纳金$",
            "再核实是否需要更正申报",
            part,
        )
    if difference > 0:
        if (match := re.fullmatch(rf"差额({_CASH}元)方向为申报不足", part)) and _number(
            match[1][:-1]
        ) == difference:
            return f"申报数比核对合计少{match[1]}"
        part = re.sub(r"差额(?:方向)?为申报不足$", "申报数低于核对合计", part)
        part = re.sub(r"([（(])少申报([）)])", r"\1申报数低于核对合计\2", part)
    return (
        part.replace("账面销售额合计", "开票与未开票明细合计")
        .replace("账面合计：", "核对合计：")
        .replace("合计为当期实际销售额", "合计为当期核对金额")
    )


def _duplicate_row(
    line: str, *, groups: dict[str, Decimal], frequency: int, kept: int, excess: Decimal
) -> str:
    # Only relabel a two-column row whose displayed arithmetic can be checked.
    fields = line.strip().strip("|").split("|")
    if len(fields) != 2:
        return line
    label, expression = (cell.strip().strip("*") for cell in fields)
    amount = re.fullmatch(rf"({_CASH})元(?:\s*[×x*]\s*(\d{{1,4}})行)?", expression)
    if not amount or (value := _number(amount[1])) is None:
        return line
    factor = int(amount[2] or 1)
    if re.fullmatch(r"(?:疑似|可能)?重复金额(?:合计|总计)?", label) and value * factor == excess:
        return line.replace(label, "暂剔除金额合计（仅多余行）", 1)
    group = re.fullmatch(rf"({_GROUP})(?:疑似)?重复金额", label)
    if group and (unit := groups.get(group[1])) and (not amount[2] or value == unit):
        if value * factor == unit * frequency:
            return line.replace(label, group[1] + "同号行合计（含保留行）", 1)
        if value * factor == unit * (frequency - kept):
            return line.replace(label, group[1] + "暂剔除金额（仅多余行）", 1)
    return line


def _duplicates(
    line: str, *, groups: dict[str, Decimal], frequency: int, kept: int, excess: Decimal
) -> str:
    if line.lstrip().startswith("|"):
        return _duplicate_row(line, groups=groups, frequency=frequency, kept=kept, excess=excess)
    if _WARNING.search(line) or re.search("若|倘若|如果|如已|如达到|如果达到|假设|例如|设定", line):
        return line
    return re.sub(
        r"(?:比例有限但|占比较低但)?(?:该)?(?:金额|比例)?(?:已|已经)(?:达|达到|超过)"
        r"(?:了)?(?:核查|审计)?重要性(?:水平|标准|阈值)(?=[。；！\s]|$)",
        "未提供重要性标准，无法据此判断是否达到",
        line,
    )


def _parts(line: str, *, edit: _Edit, question: str) -> str:
    def replace(match: re.Match[str]) -> str:
        original = match[0]
        part = original.strip()
        if not part or part in question or _WARNING.search(part):
            return original
        return original.replace(part, edit(part), 1)

    return re.sub(r"[^，。；！？|\r\n]+", replace, line)


def _checker(question: str) -> _Edit | None:
    if not question or len(question) > 1800 or _PRESERVE.search(question):
        return None
    if (
        re.search(r"(?:缺(?:少|失)?|未提交|未交)(?:自我)?声明", question)
        and "地址" in question
        and re.search("账户|税收居民|税务居民", question)
        and re.search("补件|补核|补证|核实|复核", question)
        and not re.search(
            "规定|法规|政策|条款|裁定|税务机关|认定书|已核实|已确认|已认定|已查明|居民身份证明|有效证明|认定依据",
            question,
        )
    ):
        return partial(_parts, edit=_residency, question=question)
    if (
        "差额" in question
        and "申报" in question
        and re.search("同口径|同一口径|均为不含税|全部为不含税|复核口径", question)
        and not re.search(
            "已核实|已查明|已确认|明确漏报|确认漏报|分项申报|核定|已认定|已证实|申报明细|申报表分项|"
            "分项已|申报表中|申报表内|申报构成|申报数构成|申报金额构成|已全部申报|已全额申报|其中包括|滞纳金|税率|补税|其他期间|跨期|不同口径",
            question,
        )
        and (amounts := _source_amounts(question))
        and min(amounts) >= 0
    ):
        a, b, declared = amounts
        if discrepancy := a + b - declared:
            return partial(
                _parts,
                edit=partial(_sales, declared=declared, difference=discrepancy),
                question=question,
            )
    if (
        "去重" in question
        and not re.search("重要性|阈值|核查标准|审计标准|门槛", question)
        and supporting_facts(question)
    ):
        compact = re.sub(r"[ \t]", "", question)
        frequency = re.search(rf"编号(?:各|均)出现{_COUNT}次", compact)
        kept = re.search(rf"每组(?:暂)?(?:保留|留){_COUNT}行", compact)
        if frequency and kept:
            count = _count(frequency[1])
            retained = _count(kept[1])
            groups = {
                label: Decimal(price)
                for label, price in re.findall(rf"({_GROUP})每行({_CASH})元", compact)
            }
            extra = (count - retained) * sum(groups.values(), Decimal(0))
            return partial(_duplicates, groups=groups, frequency=count, kept=retained, excess=extra)
    return None


def is_bounds_question(question: str) -> bool:
    """Only buffer a turn for which a local evidence check is available."""
    return _checker(question) is not None


def review_bounds(question: str, text: str) -> str:
    """Do not alter user quotations, ambiguous evidence or the original figures."""
    if not text or len(text) > 24000 or "~~~" in text or "```" in text:
        return text
    check = _checker(question)
    if not check:
        return text
    result = []
    for line in text.splitlines(keepends=True):
        if (
            line.lstrip().startswith((">", "#"))
            or line.startswith(("    ", "\t"))
            or _QUOTED.search(line)
            or line.strip() in question
        ):
            result.append(line)
            continue
        updated = check(line)
        result.append(updated if _DIGITS.findall(line) == _DIGITS.findall(updated) else line)
    return "".join(result)
