"""Keep the business answer first when the turn already carries a file card."""

from __future__ import annotations

import re
from collections.abc import Sequence

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from octop.infra.agents.threads.user_request import user_request_text

SAVED_LEAD = "文件已保存"
_CONFIRMATION = re.compile(r"文件已保存(?:[至到][ \t]*(?:`([^`\r\n]+)`|([^`。\r\n]+)))?。")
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


def business_reply_text(messages: Sequence[BaseMessage], reply: AIMessage) -> str:
    """Drop only a redundant success line backed by this turn's latest file card."""
    text = reply.text
    match = _CONFIRMATION.match(text)
    if not match or reply.tool_calls or reply.invalid_tool_calls:
        return text
    body = text[match.end() :].lstrip()
    if (
        len(body) < 5
        or body.startswith(("`", ">", "~~~", "请查收", "请查看", "详见附件"))
        or _UNCERTAIN.search(body)
        or not re.search(r"[一-鿿]", body)
    ):
        return text

    verified = False
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            question = user_request_text(message).strip()
            if verified and question and not _PRESERVE.search(question):
                return body
            break
        if isinstance(message, ToolMessage) and not verified:
            if message.status != "success" or not _matches_receipt(message, match[1] or match[2]):
                break
            verified = True
    return text
