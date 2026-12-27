"""Choose business manuscripts without treating source documents or short replies as drafts."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from octop.infra.agents.threads.advisory_turn import inline_advice
from octop.infra.agents.threads.document_language import prose_issue, visible_prose

_INLINE = re.compile(
    r"(?:只|仅)(?:需要|需|要|在|用)?(?:给我|给|输出|发我|写|回复|回答|回|发)?(?:发)?(?:一|1)?"
    r"(?:句|行|段微信|条微信|条短信|文字|正文|聊天|口播|微信|短信|结论|话术|短答|短句|文案|纯文本|纯文字|说结果)"
    r"|(?:不(?:用|要|需|需要|必|许|可|生成|做|出|发|给)|别|无需|禁止|免|勿).{0,8}(?:文件|附件|文档|下载|另存|导出|生成报告|网页版|word|html)"
    r"|(?:一|1)句话|只在(?:这里|对话|当前窗口)|(?:只|仅)(?:回复|回答).{0,4}(?:字|数字)|原样转发|只转发|保留原格式",
    re.I,
)
_FORMAT = re.compile(
    r"(?:\.(?:md|txt|markdown)\b|(?<![a-z])(?:md|markdown|txt)(?![a-z])|纯文本文件|源码|源文件)"
    r"|(?:输出|生成|另存|转成|导出|只要|只给|保存|交付|做成|写入|制作|格式为|提供|需要|提交|给我|返回|发我)"
    r"[^，。\n]{0,14}(?:excel|xlsx?|csv|tsv|pptx?|pdf|json|xml|工作簿|演示文稿|幻灯片)"
    r"|(?:excel|xlsx?|csv|tsv|pptx?|pdf|json)(?:文件|格式|原件|版|报表)"
    r"|(?:outputs|outbound|generated)[/\\]",
    re.I,
)
_PRODUCT = re.compile(
    r"建议书|报告|方案|清单|计划书|手册|纪要|汇报|复盘|提案|策划|底稿|脚本|问卷|文稿|讲稿|"
    r"操作指引|实施步骤|路线图|流程图|核对记录|测算表|话术|问题集|(?:\d+|[一二三四五六七八九十几两]+)\s*"
    r"(?:[个项条类份套种])?.{0,10}(?:问题|问答|建议|要点|步骤|对策|技巧|场景|策略|方法|风险)|"
    r"整理成|成稿|文档|书面|可打印|可下载|交付一份|发一份|导出|word|docx|html|网页(?:版)?",
    re.I,
)
_TITLE = re.compile(r"\A\s*#{1,2}[ \t]+([^\r\n]{2,90})(?:\r?\n|$)")
# A standalone bold document name is a title, not the lead. Keep judgements in the body.
_BOLD_TITLE = re.compile(
    r"\A\*\*([^*\r\n，。！？：:；;]{1,44}(?:报告|方案|提纲|清单|建议书|底稿|分析|说明|汇报|纪要|计划|测算|意见|备忘录|简报|指引|手册))\*\*[ \t]*\r?\n[ \t]*\r?\n"
)
_REFUSAL = re.compile(
    r"^(?:抱歉|对不起|请求失败|暂时无法|(?:我|目前)?(?:还|暂)?(?:不能|无法)(?:读取|完成|访问|提供|生成|处理|打开)|"
    r"请(?:先|您先)?(?:补充|提供|上传|确认|选择|授权)|需要您(?:先|补充)|系统繁忙|本次回复未能|正在(?:处理|分析))"
)
_FORMS = (
    "服务建议书",
    "面谈提纲",
    "财务分析报告",
    "风险自查报告",
    "经营分析报告",
    "工作底稿",
    "问题清单",
    "会议纪要",
    "咨询方案",
    "整改方案",
    "行动计划",
    "合同审查意见",
    "发言稿",
)


def typeset_default(question: str) -> bool:
    """Preserve explicit file instructions, including original Markdown receipts."""
    # A rejected format or the format of incoming evidence is not a requested output.
    requested = re.sub(
        r"(?:不需要|不想要|不用|不要|无需|拒绝|别|不喜欢)(?:给我|生成|输出|用|提供|再发|是)?\s*"
        r"(?:\.?md|markdown|纯文本)(?:格式|文件|文档|版)?"
        r"|(?:分析|参考|根据|依据|对照|用|读取|上传的)(?:附件中|这份|这个|所附|现有)?\s*"
        r"(?:excel|xlsx?|pdf|csv|markdown|md)(?:文件|报表|表格|格式)?",
        "",
        question,
        flags=re.I,
    )
    return bool(requested.strip()) and not (
        _INLINE.search(requested) or _FORMAT.search(requested) or inline_advice(requested)
    )


def manuscript_title(question: str, text: str) -> str | None:
    if not typeset_default(question) or not text or len(text) > 100_000:
        return None
    body = text.strip()
    if (
        not body
        or not re.search(r"[一-鿿]", body)
        or _REFUSAL.search(body)
        or visible_prose(text) != text
        or prose_issue(text)
        or re.search(
            r"(?:^|\n)\s*(?:[~\x60]{3}|<!doctype|<html\b)|(?:^|[ (\[])(?:outputs|outbound|generated)/",
            body,
            re.I,
        )
    ):
        return None
    compact = len(re.sub(r"\s+", "", body))
    explicit = bool(re.search(r"word|docx|html|网页版|生成文件|整理成文档", question, re.I))
    sections = len(
        re.findall(r"(?m)^\s*(?:#{1,4}\s|[-*+]\s|\d+[.、)）]|[一二三四五六七八九十]+、|\|)", body)
    )
    if not explicit and not (
        (_PRODUCT.search(question) and (compact >= 65 or sections >= 2))
        or compact >= 420
        or (compact >= 145 and sections >= 2)
    ):
        return None
    if compact < 12 or (compact < 100 and body.endswith(("？", "?")) and sections < 2):
        return None
    if match := _TITLE.match(body) or _BOLD_TITLE.match(body):
        title = re.sub(r'[\x60*#<>:"|?？*\\/\x00-\x1f]', "", match[1]).strip(" .。")
        if (
            2 <= len(title) <= 48
            and re.search(r"[一-鿿]", title)
            and title
            not in {
                "计算结果",
                "核心判断",
                "结论",
                "关键数字",
                "关键数据",
                "依据",
                "复核结果",
                "摘要",
                "一、结论",
            }
        ):
            return title
    for name in (*_FORMS, "业务分析报告"):
        if name in question:
            return name
    if "进场" in question and "验收" in question:
        return "进场核对与验收安排"
    if "建议书" in question and "内部" in question:
        return "服务范围比选与内部复核"
    if "步" in question and "演示" in question:
        return "现场演示与面谈稿"
    if re.search(r"测算(?:小|明细)?表(?![述达明现])", question):
        return "现场测算表"
    if "微信" in question and "开场" in question:
        return "分岗位邀约与演示开场"
    if "初访" in question and "电话" in question:
        return "初访判断与回访提纲"
    if "复核" in question and "小时" in question and re.search(r"接单|怎么接|经办|报价", question):
        return "接单测算与排期建议"
    if "清单" in question or "问题" in question and "问" in body:
        return "业务问题清单"
    if "话术" in question:
        return "客户沟通话术"
    if "方案" in question or "建议" in question:
        return "业务建议方案"
    return "业务分析报告"


def public_manuscripts(extra: Any) -> list[dict[str, str]]:
    """Project a receipt, never provider fields, file content or an absolute workspace path."""
    entries = extra.get("kxcz_deliverables") if isinstance(extra, dict) else None
    if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict):
        return []
    item = entries[0]
    keys = ("id", "name", "path", "kind", "producer")
    if not all(isinstance(item.get(k), str) for k in keys):
        return []
    if (
        not re.fullmatch("[a-f0-9]{64}", item["id"])
        or item["kind"] not in {"created", "updated"}
        or not re.fullmatch(r'[^<>:"|?*\\/\x00-\x1f]{1,80}\.docx', item["name"])
        or Path(item["name"]).stem.startswith(".")
        or item["path"] != "generated/" + item["name"]
    ):
        return []
    return [{k: item[k] for k in keys}]
