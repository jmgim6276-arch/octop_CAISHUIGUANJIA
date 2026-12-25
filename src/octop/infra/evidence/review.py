"""Check a claimed citation against one retrieved document, never a search snippet."""

import re
from datetime import date

_NUMBER = r"[一二三四五六七八九十百千〇零0-9]{1,12}"
_ARTICLE = rf"第{_NUMBER}条(?:之{_NUMBER})?"
# Some tax announcements use 一、二、三、 in the text and 第三条 in the
# issuer's repeal notice. Only recognize block-level headings of that style.
_ORDINAL = re.compile(r"^[ \t　]*([一二三四五六七八九十百]{1,6})、", re.MULTILINE)
# A reference in the middle of a sentence must not start a new article.
_HEADING = re.compile(
    r"(?:^|(?<=[。；]))[ \t　]*(?:#{1,6}[ \t]+)?(?:\*\*)?"
    rf"(?P<name>{_ARTICLE}|第{_NUMBER}[章节]|附件(?=[\d：:\s]))(?:\*\*)?",
    re.MULTILINE,
)
# Only an explicit, dated repeal of a whole article in this document is conclusive.
_REPEAL = re.compile(
    rf"(?:^|[，。；：])本文(?P<article>{_ARTICLE})(?:及附件)?自(?P<year>\d{{4}})年"
    r"(?P<month>\d{1,2})月(?P<day>\d{1,2})日起废止(?=[。；]|$)"
)


def _compact(value: str) -> str:
    return "".join(value.split())


def _identity(value: str) -> str:
    text = _compact(value)
    if text.startswith("《") and text.endswith("》"):
        text = text[1:-1]
    return text.translate(str.maketrans("〔〕【】", "[][]"))


def _day(value: str) -> date | None:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _literal(value: str) -> str:
    # Rejoin wrapped Chinese lines, without turning two numbers into one amount.
    return re.sub(r"(?<![0-9A-Za-z]) | (?![0-9A-Za-z])", "", " ".join(value.split()))


def _check_text(content: str, article: str, quote: str) -> tuple[str, str]:
    if not re.fullmatch(_ARTICLE, article) or not quote:
        return "待复核", "请提供完整条号和所引原文。"
    if not content.strip():
        return "未找到", "来源中未找到正文，不能用摘要替代原文。"

    headings = list(_HEADING.finditer(content))
    matches = [i for i, heading in enumerate(headings) if heading["name"] == article]
    if not matches:
        return "未找到", "在所取正文中未定位到该条号。"
    if len(matches) > 1:
        return "待复核", "正文中同一条号出现多次，需确认版本及附件范围。"
    index = matches[0]
    if any(h["name"] == "附件" for h in headings[:index]):
        return "待复核", "该条号出现在附件标记之后，需先确认所引文件。"
    end = headings[index + 1].start() if index + 1 < len(headings) else len(content)
    body = _literal(content[headings[index].end() : end])
    excerpt = quote.removeprefix(article)
    if len(excerpt) < 2 or not any(c.isalnum() for c in excerpt):
        return "待复核", "请提供条号之外的引用原文。"
    offset = body.find(excerpt)
    if offset < 0 or (quote.startswith(article) and offset != 0):
        return "不匹配", "在所引条款内未找到一致的原文。"
    if re.search(_ARTICLE, body[:offset]):
        return "待复核", "引文前还有未分段的条号，无法确认条款边界。"
    if offset and body[:offset].endswith(("不", "不得", "禁止")):
        return "待复核", "引文前有否定用词，需核对完整表述。"
    after = body[offset + len(excerpt) :]
    if (offset and excerpt[0].isdigit() and body[offset - 1] in "0123456789.,-−") or (
        excerpt[-1].isdigit() and re.match(r"[.,]?\d", after)
    ):
        return "不匹配", "引用的数值并非完整原文数值。"
    return "匹配", "文号或完整标题、条号和引文一致。"


def _check_period(evidence: dict[str, str], article: str, as_of: str) -> tuple[str, str]:
    when = _day(as_of)
    start = _day(evidence.get("valid_from", ""))
    end = _day(evidence.get("valid_until", ""))
    if not when:
        return "待复核", "缺少有效的业务日期。"
    if start and end and start > end:
        return "待复核", "来源的生效日期与截止日期矛盾。"
    if start and when < start:
        return "未生效", f"本版本自 {start} 生效，需另查业务当期版本。"
    if end and when > end:
        return "已失效", f"本版本的有效期截至 {end}。"

    effective = _compact(evidence.get("effective", ""))
    summary = _compact(evidence.get("summary", ""))
    if effective in {"部分失效", "部分废止"}:
        notices = [m for m in _REPEAL.finditer(summary) if m["article"] == article]
        if len(notices) == 1:
            note = notices[0]
            repeal = _day(f"{note['year']}-{note['month']:0>2}-{note['day']:0>2}")
            if repeal:
                if when < repeal:
                    return "待复核", f"本条自 {repeal} 废止，需另查业务当期版本。"
                return "已失效", f"文件部分失效，来源明确本条自 {repeal} 废止。"
        return "部分失效", "来源未明确本条在业务当日的效力，需核对废止范围及当期版本。"
    if effective not in {"现行有效", "全文有效", "有效"}:
        return "待复核", "来源未能证明本条在业务当日有效，需另查当期版本。"
    if not start or not end:
        return "待复核", "缺少可验证的有效期起止日期。"
    if re.search(r"失效|废止|修订|修改|停止执行", summary + evidence.get("content", "")):
        return "待复核", "来源提示效力或版本变动，需核实业务当期适用条款。"
    return "已核对", f"业务日期位于来源标明的有效期（{start} 至 {end}）内。"


def review_citation(
    *, evidence: dict[str, str], reference: str, article: str, quote: str, as_of: str
) -> dict[str, str]:
    """Report literal agreement and date coverage separately from legal interpretation."""
    reference = _identity(reference)
    article = _compact(article)
    identifiers = {_identity(evidence.get(key, "")) for key in ("title", "document_number")}
    identifiers.difference_update({"", "无", "未知", "暂无", "无文号", "未提供", "-", "—"})
    if not evidence.get("source", "").strip() or not reference or not identifiers:
        return {"status": "待复核", "text_status": "待复核", "reason": "缺少来源、完整标题或文号。"}
    if reference not in identifiers:
        return {
            "status": "不匹配",
            "text_status": "不匹配",
            "reason": "所引文号或标题与来源不一致。",
        }

    content = evidence.get("content", "")
    numbered = False
    if not any(re.fullmatch(_ARTICLE, h["name"]) for h in _HEADING.finditer(content)):
        items = _ORDINAL.findall(content)
        if items[:2] == ["一", "二"] and len(set(items)) == len(items):
            numbered = True
            content = _ORDINAL.sub(r"第\1条 ", content)
    text_status, reason = _check_text(content, article, _literal(quote))
    if evidence.get("truncated") == "true" or "（已截断）" in content + evidence.get("summary", ""):
        return {
            "status": "待复核",
            "text_status": text_status,
            "reason": reason + "来源内容不完整，需核对未截断的详情。",
        }
    if text_status != "匹配":
        return {"status": text_status, "text_status": text_status, "reason": reason}
    status, period_reason = _check_period(evidence, article, as_of)
    if numbered:
        if status == "已核对":
            status = "待复核"
        reason = "按正文中文序号定位到引文，请确认条次。"
    return {"status": status, "text_status": text_status, "reason": reason + period_reason}
