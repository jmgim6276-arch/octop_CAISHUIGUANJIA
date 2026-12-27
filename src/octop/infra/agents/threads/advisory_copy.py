"""Narrow checks for finished adviser copy, shared by streaming and history."""

from __future__ import annotations

import re

from langchain_core.messages import HumanMessage, ToolMessage

from octop.infra.agents.threads.user_request import plain_text_task, user_request_text

_COPY = re.compile(
    r"照抄|原句|原样|逐字|引用|翻译|改错|批改|按模板|原文|润色|编辑|另存|文件|反例|纠错"
)
_PITCH = re.compile(r"话术卡|微信.{0,24}演示|演示.{0,24}微信")
_DRAFT = re.compile(r"内部讨论稿|内部比选稿")
_FEE = re.compile(
    r"(?:也|并且|并|而且|、|，)?(?:不(?:再|另行|另外|额外|另)?收(?:取费用|费|钱)|免费提供|无需付费)"
    r"(?=[，。、；！？\s|或])"
)


def copy_request(messages: object) -> str:
    if not isinstance(messages, (tuple, list)):
        return ""
    for msg in reversed(messages):
        if isinstance(msg, ToolMessage) and (
            msg.name not in {"read_file", "ls", "glob"}
            or (isinstance(msg.artifact, dict) and msg.artifact.get("kxcz_deliverables"))
        ):
            return ""
        if isinstance(msg, HumanMessage):
            q = user_request_text(msg)
            if not plain_text_task(msg, q) or _COPY.search(q):
                return ""
            return q if _PITCH.search(q) or _DRAFT.search(q) else ""
    return ""


def checked_copy(question: str, text: str) -> str:
    if not question or not text or len(text) > 24000 or "~~~" in text or "\x60\x60\x60" in text:
        return text
    if _DRAFT.search(question):
        # Publication happens after this model call. Do not predict a file receipt.
        return re.sub(
            r"(?:本稿|本次|本轮)?(?:在对话内交付[，,])?未(?:另行|另外|单独)?生成(?:任何)?文件[；。，]",
            "",
            text,
        )
    if not _PITCH.search(question):
        return text
    lines = text.splitlines()
    rows = [
        i
        for i, line in enumerate(lines)
        if line.strip().startswith("|") and line.strip().endswith("|")
    ]
    if len(rows) < 3 or len(rows) != rows[-1] - rows[0] + 1:
        return text
    head = lines[rows[0]]
    if not re.search("话术|照说|照念|口播|微信|开场|怎么说", head):
        return text
    if not re.search("已批准|已确认|承诺免费|无需付费|免收|不收费|不另收费|免费提供", question):
        for i in rows[2:]:
            line = lines[i]
            if not re.search("内部|报告|疑点", line) or re.search(
                "不能说|不能承诺|不承诺|不要说|未必|并非", line
            ):
                continue
            lines[i] = _FEE.sub("费用按双方约定", line)
            lines[i] = re.sub(r"(?<=[\u4e00-\u9fff])费用按双方约定", "，费用按双方约定", lines[i])
    # Drop only a short format recap adjacent to a complete table.
    if not re.search("说明|总结|原因|分析|点评|补充", question):
        tail = "\n".join(lines[rows[-1] + 1 :]).strip()
        if re.fullmatch(
            r"(?:[一二三四五六七八九十\d]+(?:行|张卡|列)|以上(?:表格|卡片))[^。\n]{1,100}。", tail
        ):
            lines = lines[: rows[-1] + 1]
    return "\n".join(lines)
