"""Keep the business answer first when the turn already carries a file card."""

from __future__ import annotations

import re
from collections.abc import Sequence

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from octop.infra.agents.threads.advisory_copy import checked_copy, copy_request
from octop.infra.agents.threads.advisory_review import is_advisory_question, review_advisory
from octop.infra.agents.threads.answer_scope import check_answer_scope
from octop.infra.agents.threads.answer_tables import check_answer_tables
from octop.infra.agents.threads.business_checks import check_order_schedule, supporting_facts
from octop.infra.agents.threads.business_tables import check_sales_reply
from octop.infra.agents.threads.contract_summary import check_contract_summary
from octop.infra.agents.threads.evidence_bounds import is_bounds_question, review_bounds
from octop.infra.agents.threads.order_decision import order_decision
from octop.infra.agents.threads.user_request import plain_text_task, user_request_text

_SAVED = ("文件已保存", "已保存")
_CONFIRMATION = re.compile(r"(?:文件)?已保存(?:[至到][ \t]*(?:`([^`\r\n]+)`|([^`。\r\n]+)))?。")
_PRESERVE = re.compile(
    r"路径|位置|文件名|在哪里|在哪儿|存到哪|保存在哪|保存至哪|保存了|已保存|保存成功|"
    r"是否|状态|回执|存好|保存好|(?:不要|不必|不许|勿|别|禁止|无需).{0,6}保存|"
    r"原文|原样|照抄|逐字|逐句|引用|格式|模板|开头|首句|第一句|首行.{0,6}(?:回复|回答)|"
    r"\b(?:path|where|saved|location|format|verbatim)\b",
    re.I,
)
_UNCERTAIN = re.compile(
    r"失败|异常|有误|无法|不确定|未能|暂未|未交付|未保存|不成功|"
    r"^(?:但|不过)?尚未|(?:附件|文件|报告|表格|下载|发送).{0,6}尚未|"
    r"尚未.{0,6}(?:附件|文件|交付|保存|上传|下载|发送|写入)"
)


def saved_lead_pending(start: str) -> tuple[bool, bool]:
    """Keep incremental tokens and the final receipt matcher in sync."""
    return (
        any(lead.startswith(start) for lead in _SAVED),
        any(start.startswith(lead + mark) for lead in _SAVED for mark in "。至到"),
    )


def _matches_receipt(message: ToolMessage, location: str | None) -> bool:
    if message.name not in {
        "write_file",
        "edit_file",
        "execute",
        "execute_shell_command",
        "reconcile_invoice_ledger",
        "run_tax_calculation",
    } or not isinstance(message.artifact, dict):
        return False
    entries = message.artifact.get("kxcz_deliverables")
    if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict):
        return False
    entry = entries[0]
    return (
        entry.get("kind") in ("created", "updated")
        and isinstance(entry.get("name"), str)
        and isinstance(entry.get("path"), str)
        and re.fullmatch(r"[a-f0-9]{64}", str(entry.get("id"))) is not None
        and re.fullmatch(r"[a-f0-9]{64}", str(entry.get("digest"))) is not None
        and (location is None or location in (entry["path"], entry["name"]))
    )


def sales_summary(message: BaseMessage) -> str:
    if (
        not isinstance(message, ToolMessage)
        or message.status != "success"
        or not _matches_receipt(message, None)
    ):
        return ""
    entry = message.artifact["kxcz_deliverables"][0]
    summary = entry.get("table_summary")
    if (
        isinstance(summary, str)
        and summary.startswith("申报数")
        and entry["path"].lower().endswith(".csv")
    ):
        return summary
    return ""


def review_question(messages: object) -> str:
    """Only hold self-contained tasks where a local check can change the answer."""
    if not isinstance(messages, (list, tuple)) or not messages:
        return ""
    # Permit a single, successful, local calculation to inform this turn.
    # Never step back through other tools, an approval or another user's message.
    last = messages[-1]
    if isinstance(last, ToolMessage):
        if (
            last.name != "check_order_capacity"
            or last.status != "success"
            or len(messages) < 3
            or not isinstance(messages[-2], AIMessage)
            or len(messages[-2].tool_calls) != 1
            or messages[-2].tool_calls[0].get("name") != last.name
            or not last.tool_call_id
            or messages[-2].tool_calls[0].get("id") != last.tool_call_id
        ):
            return ""
        messages = messages[:-2]
    human = messages[-1]
    if not isinstance(human, HumanMessage):
        return ""
    text = user_request_text(human)
    if len(text) > 1800:
        return ""
    # Remove only a stand-alone negative instruction for this read-only review.
    # Never alter the request sent to a model or used in permission checks.
    text = re.sub(
        r"(?:^|(?<=[，。！？；\n]))(?:无需|不用|不要)(?:联网(?:或|和|、))?(?:实际)?执行操作(?=[。！\n]|$)",
        "",
        text,
    ).replace("。。", "。")
    if not plain_text_task(human, text) or re.search(
        "原话|原文|照抄|原样|逐字|引用|翻译|按模板|润色|生成.{0,4}文件.{0,12}保存|按上文|刚才|上一轮",
        text,
    ):
        return ""
    if len(messages) > 1 and not re.search("只用以下|仅用以下|仅依据以下|只用下列", text):
        return ""
    if is_bounds_question(text) or is_advisory_question(text) or _cash_flow_comparison(text):
        return text
    if re.search(r"时间价值|汇总.{0,50}不联系|声明.{0,80}地址", text, re.S):
        return text
    if re.search(r"去重|[订定]金|含税", text) and supporting_facts(text):
        return text
    return ""


def _cash_flow_comparison(question: str) -> bool:
    return (
        "现金流" in question
        and "利润" in question
        and "费用" in question
        and not re.search(
            "行业|参考|比较|同[行期]|上期|历史|目标|预算|原文|标准|基准|偏高|偏低|例子|举例|改写|假如",
            question,
        )
        and bool(re.search("仅(?:用|依据)|只用|仅按", question))
    )


def review_generated_answer(question: str, text: str) -> str:
    if not question or not text.strip() or len(text) > 24000 or "```" in text or "~~~" in text:
        return text
    if is_advisory_question(question):
        revised = review_advisory(question, text)
        if revised != text:
            return revised
    text = review_bounds(question, text)
    if _cash_flow_comparison(question):
        text = re.sub(
            r"(?m)(?<![>])(?<=[，。])费用占比偏(?:高|低)(?=[，。])",
            "费用水平需结合可比数据判断",
            text,
        )
    text = check_answer_scope(question, text)
    text = check_answer_tables(question, text)
    text = check_order_schedule(question, text)
    return check_contract_summary(question, text)


def business_reply_text(messages: Sequence[BaseMessage], reply: AIMessage) -> str:
    """Use only this turn's latest file card to check a conclusion or omit a save notice."""
    text: str = reply.text
    match = _CONFIRMATION.match(text)
    if reply.tool_calls or reply.invalid_tool_calls:
        return text
    if (
        text.strip()
        and reply.response_metadata.get("finish_reason")
        not in {"length", "content_filter", "max_tokens"}
        and not text.startswith(("抱歉", "无法", "对不起", "我不能"))
        and (decision := order_decision(messages))
    ):
        return decision
    if request := copy_request(messages):
        text = checked_copy(request, text)
    if question := review_question(messages):
        return review_generated_answer(question, text)
    body = text[match.end() :].lstrip() if match else text
    preserve = (
        not match
        or len(body) < 5
        or body.startswith(("`", ">", "~~~", "请查收", "请查看", "详见附件"))
        or _UNCERTAIN.search(body)
        or not re.search(r"[一-鿿]", body)
    )
    receipt = None
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            question = user_request_text(message).strip()
            if receipt and question:
                if re.search("原样|原文|照抄|逐字|逐句|引用|原话|原封不动", question):
                    return text
                result = body if not preserve and not _PRESERVE.search(question) else text
                return check_sales_reply(result, sales_summary(receipt))
            break
        if isinstance(message, ToolMessage) and receipt is None:
            location = (match[1] or match[2]) if match else None
            if message.status != "success" or not _matches_receipt(message, location):
                break
            receipt = message
    return text
