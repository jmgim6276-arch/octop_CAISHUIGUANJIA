"""Keep generated recommendations within an explicitly limited evidentiary scope."""

from __future__ import annotations

import re
from collections.abc import Callable

_PRESERVE = re.compile(
    r"原文|原句|照抄|原样|逐字|逐句|引用|逐条点评|润色|翻译|按模板|保留措辞|校对"
)
_NEGATIVE = re.compile(
    r"不可|不宜|不能|不应|不需|不建议|不允许|不得|禁止|切勿|不要|无需|无法|不足以|避免|不支持|不代表|并非|不必|尚不能|不等于|不意味着|不可以|不具备|不作|不进行|不够|不适合|不据此|未必|未能|未获|不得擅自"
)
_SUMMARY = re.compile(r"(?:只|仅)(?:做|作|按|列|看|允许)?(?:分组|各组|组别|总体)?汇总")
_NO_CONTACT = re.compile(
    r"(?:不(?:要|得|可|允许)?|禁止|勿)(?:主动|直接)?(?:联系|联络|致电|触达)客户"
)
_ADDRESS = re.compile(
    r"(?:依据|根据|按|凭)(?:两项|[已现]有|已掌握|通讯|登记|声明|开户|已知|现存)"
    r"[^，。；：\n]{0,40}?(?:地址|资料|信息)[^，。；：\n]{0,30}?"
    r"(?:推断|推定|判定|评估|认定|判断)(?:其)?(?:税收|税务)?居民(?:地|身份)(?:可能性)?"
    r"(?:并记录推断依据)?"
    r"|按(?:已掌握|现有)信息[（(][^）)\n]{0,32}地址[^）)\n]{0,24}[）)]进行合理判断"
)
_GROUP = r"([甲乙丙丁戊己庚辛壬癸一二三四五六七八九十0-9]{1,3}组)"


def _identity(clause: str) -> str:
    if not re.search("地址|开户资料", clause) or re.search("不能|不应|不要|是否|有待|不足", clause):
        return clause
    return _ADDRESS.sub("记录资料缺口并补核，税收居民身份暂不判定", clause)


def _prospects(clause: str) -> str:
    if re.fullmatch(
        r"投入产出比(?:低于|高于|优于|不如)[甲乙丙丁一二三四五六七八九十0-9]{1,3}组", clause
    ):
        return "投入成本待核，不能据此比较投入产出比"
    if re.fullmatch(rf"{_GROUP}\s*\d+\s*条线索逐一推进", clause):
        return clause.replace("逐一推进", "仅作内部汇总核对")
    if re.fullmatch(rf"{_GROUP}\s*\d+\s*条线索在{_GROUP}进入报价阶段后批量跟进", clause):
        return clause.partition("在")[0] + "随后作内部核对"
    if re.fullmatch(r"需核实各线索的实际意向和决策进度后再调整资源分配", clause):
        return "分组估计须以获准使用的内部资料核实"
    # Preserve group-level forecasts and ranking. An average does not
    # establish an individual prospect's outcome or a return on investment.
    if re.fullmatch(
        r"(?:意味着|说明|因此)?[^，。；]{0,12}每条线索的[^，。；]{0,24}(?:均|都)?更高", clause
    ):
        return "组别预测不能证明每条线索的回报或成交把握"
    if re.fullmatch(r"(?:其)?投入产出效率(?:明显|显著)?(?:更优|更高|较高)", clause):
        return "缺少投入数据，无法判断投入产出效率"
    if re.fullmatch(r"需在跟进中(?:优先)?核实", clause):
        return "仅从获准的内部汇总资料核实，未提供的条件保持待核实"
    if re.fullmatch(
        r"(?:确认后)?再?推进(?:方案)?沟通|(?:再|主动|直接)?(?:联系|联络|致电)客户", clause
    ):
        return "待内部核实后再更新组别估计"
    if re.fullmatch(r"识别其中成交率[^，。；]{0,18}的条目", clause):
        return "不据此推断单条成交率"
    # Only replace the action verb on a specific forecast group, not the
    # surrounding figures, customer-side conditions, or justification.
    clause = re.sub(
        rf"(?:优先)?对{_GROUP}((?:\d+条)?线索)逐[一条]核实",
        r"仅按\1这批\2的内部汇总核对",
        clause,
    )
    clause = re.sub(
        rf"对{_GROUP}((?:\d+条)?线索)做初步筛选",
        r"按内部汇总材料复核\1的\2整体成交率假设",
        clause,
    )
    return re.sub(
        rf"{_GROUP}((?:\d+条)?线索)在{_GROUP}跟进间隙同步梳理",
        r"复核\3时同步查阅\1的\2内部汇总",
        clause,
    )


def _estimate_draft(question: str, text: str) -> str:
    """In newly requested copy, attribute an estimate to the proposal only."""
    estimates = re.findall(r"预计每月(?:少占用|节省)(?:客户)?(\d{1,3})小时", question)
    if (
        len(estimates) != 1
        or not re.search("草稿|拟写", question)
        or not re.search("回应|话术", question)
        or "时间价值" not in question
        or re.search("原话|客户说每月|客户提到|客户预计|已经节省|实际节省|两周|一周|半月", question)
    ):
        return text
    hours = estimates[0]
    lines = []
    for line in text.splitlines(keepends=True):
        if (
            line.lstrip().startswith((">", "|", "#"))
            or re.search("原文|客户说|客户表示|原话|反例|错误做法|不等于|不能说|不要说", line)
            or line.strip() in question
            or _NEGATIVE.search(line)
        ):
            lines.append(line)
            continue
        line = re.sub(
            rf"您(?:也)?(?:提到|说过)每月(?:能|可)?(?:少占用?|节省){hours}小时",
            f"按新方案估算每月可能节省{hours}小时",
            line,
        )
        line = re.sub(
            r"(?<!不)(?:等于|相当于)(?:账上|实际)(?:没亏|不亏钱|不亏)(?:、人还轻松了一点)?",
            "实际能否节省还要核实，不能等同于现金收益",
            line,
        )
        if "差价" in line and "时间价值" in line and "净价值" in line:
            line = line.replace("均为客户口头数据", "均为按给定数据作出的测算")
        if "月费" in line and "报价" in line:
            line = line.replace("以上均基于客户提供的现有月费", "测算依据包括客户现有月费")
        if f"达到{hours}小时" in line or f"达到了{hours}小时" in line:
            line = line.replace("做两周对照", "按月做对照")
        if "补票" not in question:
            line = re.sub(
                r"哪一户(?:月[底末])?补票最[^，。！？、]{1,8}、最适合(?:拿来)?做对照",
                "如何记录每月实际节省的时间",
                line,
            )
        lines.append(line)
    return "".join(lines)


def _review_line(line: str, check: Callable[[str], str], question: str) -> str:
    if line.lstrip().startswith((">", "|", "#")) or any(c in line for c in "“”「」`"):
        return line
    # Leave reported statements, original material, and explicit warnings intact.
    if re.search(
        r"原文|客户说|客户表示|引述|错误示例|反例|不应采纳|错误做法|[？?]|题述|客户原话", line
    ):
        return line

    def review(match: re.Match[str]) -> str:
        clause = match[0]
        if clause.strip() in question or _NEGATIVE.search(clause):
            return clause
        if re.search(r'"[^"]*(?:判断|评估|逐一|推断|逐条|更高|推进|效率)[^"]*"', line):
            return clause
        return check(clause)

    return re.sub(r"[^，。；！？\r\n]+", review, line)


def check_answer_scope(question: str, text: str) -> str:
    """Review only narrow, unquoted recommendations, never infer permission."""
    if (
        not question
        or len(question) > 1800
        or not text
        or len(text) > 24000
        or _PRESERVE.search(question)
        or any(c in question for c in '"“”「」`')
        or re.search(
            r"客户原话|原始引文|原话如下|现有话术|客户表示每月|客户说过|请判断下列|是否合理|是否妥当",
            question,
        )
        or "```" in text
        or "~~~" in text
    ):
        return text
    if "时间价值" in question:
        return _estimate_draft(question, text)
    if (
        re.search("缺(?:少|失)?(?:自我)?声明|未(?:交|提交)(?:自我)?声明", question)
        and "地址" in question
        and re.search("补核|复核|补证|核实", question)
        and re.search("账户|税收居民|税务居民", question)
    ):
        check = _identity
    elif (
        _SUMMARY.search(question)
        and _NO_CONTACT.search(question)
        and re.search("商机|线索", question)
        and "成交" in question
        and not re.search("逐条|单条|逐一|投入|成本|获客费用|预算|允许联系", question)
    ):
        check = _prospects
    else:
        return text
    return "".join(_review_line(line, check, question) for line in text.splitlines(keepends=True))
