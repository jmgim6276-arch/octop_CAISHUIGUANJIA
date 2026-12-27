"""Read the user's question without treating attached evidence as instructions."""

from __future__ import annotations

import re

from langchain_core.messages import HumanMessage

# build_content_from_message appends path hints and extracted documents as
# separate paragraphs. Only interpret these headers on an actual attachment turn.
_ATTACHMENT = re.compile(
    r"(?:\A|\r?\n\r?\n)(?:\[附件\] |\[Attachment\] |\[附件正文：|\[Attachment text: )"
)


def user_request_text(human: HumanMessage) -> str:
    """Return the question for routing only, leaving the model's full message intact."""
    if human.additional_kwargs.get("lc_source") == "summarization":
        return ""
    text = human.text
    if human.additional_kwargs.get("octop_inbound_attachments"):
        return _ATTACHMENT.split(text, maxsplit=1)[0]
    return text


def plain_text_task(latest: HumanMessage, text: str) -> bool:
    """Exclude attachments and tasks requiring additional tools or material."""
    return not (
        len(text) > 1800
        or (
            isinstance(latest.content, list)
            and any(
                not isinstance(part, str) and part.get("type") != "text" for part in latest.content
            )
        )
        or latest.additional_kwargs.get("octop_inbound_attachments")
        or latest.additional_kwargs.get("octop_composer_context")
        or re.search(
            r"脚本|命令|终端|代码|工具|技能|附件|原文件|上传|工作簿|图表|柱状图|绘图|编程|并行|委派|"
            r"联动|连接器|调用|根据上|已有文件|编辑|更新文件|运行|执行|发邮件|发送给|读取|导入|知识库|"
            r"资料库|另存|另附|另生成|发给|日历|提醒|定时|另导出|再生成|另做|再做|"
            r"https?://|python|excel|shell|\.(?:xlsx?|docx?|pdf|pptx?|png|jpe?g)\b",
            text,
            re.I,
        )
    )


def inline_output(latest: HumanMessage, text: str) -> str:
    """Return 'chat', an explicit file path, or empty for a general workflow."""
    if not plain_text_task(latest, text) or not _only_supplied_data(text):
        return ""
    if re.search("只在聊天|仅在聊天|只要文字", text) and re.search(
        "不生成文件|无需文件|不要文件", text
    ):
        return "chat"
    # Require an affirmative, single-output instruction. A quoted, negated or
    # partial path alone cannot turn a discussion into a request to write.
    target = re.search(
        r"(?:^|[。，；！\n])\s*(?:请)?(?:只|仅)生成(?:一|1)(?:个|份)文件[，, ]+\s*"
        r"(?:请)?(?:保存到|保存至|写入)\s*(outputs/[\w（）() -]{1,100}\.(?:md|csv|tsv|txt))(?=$|[\s。；！])",
        text,
        re.I,
    )
    return (
        target.group(1)
        if target
        and not re.search(
            r"(?:不要|不应|不必|不用|无需|不允许|不准|不|勿|别|禁止).{0,6}(?:保存|写入|生成文件|创建文件)|只在聊天|仅在聊天|举例|例如|示例|仅说明|假如",
            text,
        )
        and len(re.findall(r"\.(?:md|csv|tsv|txt)\b", text, re.I)) == 1
        and text.count("outputs/") == 1
        else ""
    )


def _only_supplied_data(text: str) -> bool:
    """Require explicit limits on both sources and network access."""
    return bool(
        re.search(
            r"(?:只用|仅用|仅依据|仅根据)(?:以下|下列|上述|给定|所给|这些)(?:数据|数字|信息|条件)",
            text,
        )
        and re.search("不联网|无需联网|禁止联网|离线", text)
    )
