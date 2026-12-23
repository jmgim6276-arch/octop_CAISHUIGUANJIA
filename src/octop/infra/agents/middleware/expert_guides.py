"""Fold independent guide lookups into one ordinary model tool round.

No backend reads or synthetic tool calls here: the harness applies its final
per-turn tool filters *after* host middleware and owns approval and execution.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import HumanMessage, SystemMessage
from octop_harness.middleware.runtime import runtime_config

from octop.infra.agents.threads.user_request import user_request_text
from octop.infra.company_accounts.model_client import COMPANY_PROVIDER
from octop.infra.content.catalog import ContentError, distributable_path

# Parse only published AGENTS.md conventions. The user supplies
# the topic, never a path. Leave conditional or multi-skill instructions alone.
_START = re.compile(
    r"^(?:开始任务)?先读取\s*`COMMON\.md`(?:\s*和\s*(`资料清单\.md`))?(?=[。，]|$)",
    re.MULTILINE,
)
_ENTRY = re.compile(
    r"^- ([^：:`\r\n]+)[：:][ \t]*`(?:tools/wuwen/([a-zA-Z0-9一-龥][a-zA-Z0-9一-龥_-]{0,79})/SKILL\.md"
    r"|(kxcz-[a-z0-9][a-z0-9-]{0,74}))`(?:（技能包 [A-Za-z0-9-]+）)?[。.]?[ \t]*$",
    re.MULTILINE,
)
_ALIASES = {
    "记账凭证-wuwen": r"编[制写].{0,6}凭证|会计分录|借贷分录",
    "合同审查-wuwen": r"合同|条款|协议",
    "tax-planning-consultant": r"税负|税率|税后|税收方案",
    "税费计算-wuwen": r"销项|进项|增值税|价税|含税|应纳税",
    "kxcz-financial-analysis": r"经营复盘|经营分析|财务分析|财报分析",
}
# Tax desk 1.0.6 lists no skill paths. Recognize its final instruction and
# explicit business topics only. Runtime slugs must still be visible below.
_TAXDESK_RULE = (
    "先读 COMMON.md，按任务选择已挂载的技能和资料。仅向用户说明业务名称，不展示内部目录与来源标识。"
)
_TAXDESK_TOPICS = {
    "kxcz-tax-audit-papers": "税审底稿、税审工作底稿、税务审计",
    "kxcz-tax-consulting": "税务咨询",
    "kxcz-accounting-standards": "会计准则",
    "kxcz-crs": "CRS、账户尽职调查",
    "kxcz-solo-company": "一人公司",
    "kxcz-financial-analysis": "经营分析、财务分析、财报分析、经营复盘",
    "kxcz-pyramid-principle": "金字塔原理",
    "tax-planning-consultant": "税务筹划",
    "合同涉税审核": "合同涉税审核、合同涉税审查",
    "税费计算": "税费计算",
}
_SKIP = re.compile(
    r"(?:禁止|勿|不允许|不准|不要|不用|不得|无需|不能|不可|别|不必|不).{0,6}"
    r"(?:读取|读.{0,6}(?:文件|资料|材料|指南|文档)|工具|技能|读写|并行|并列|同时读)"
    r"|(?:顺序|依次|逐个|逐一|串行)读"
)


def guide_middleware(manifest_id: str, system_prompt: str | None) -> ExpertGuides | None:
    if not re.fullmatch(r"kxcz-[a-z0-9][a-z0-9-]{0,74}", manifest_id):
        return None
    return ExpertGuides(system_prompt or "")


def guide_paths(prompt: str, text: str, skills: list[Any]) -> list[str]:
    """Resolve the same visible, unambiguous guide set in the client and release checks."""
    if _SKIP.search(text):
        return []
    prompt = prompt.replace("\r\n", "\n")
    start = _START.search(prompt)
    if start:
        entries = _ENTRY.findall(prompt, start.end())
    elif prompt.rstrip().endswith("\n\n" + _TAXDESK_RULE):
        entries = [(topic, "", slug) for slug, topic in _TAXDESK_TOPICS.items()]
    else:
        return []
    # Short fragments such as 清单 can refer to several business contexts.
    minimum = 2 if len(entries) == 1 else 3
    direct, related = set(), set()
    for title, mounted, standard in entries:
        slug = mounted or standard
        if any(term.strip() in text for term in title.split("、") if len(term.strip()) >= minimum):
            direct.add((slug, bool(mounted)))
        elif (
            slug in _ALIASES
            and re.search(_ALIASES[slug], text)
            # E.g. a contract mentioning a tax rate need not be tax planning.
            and (len(entries) == 1 or slug not in {"tax-planning-consultant", "税费计算-wuwen"})
        ):
            related.add((slug, bool(mounted)))
    matches = direct or related
    if len(matches) != 1:
        return []
    slug, is_mount = matches.pop()
    try:
        distributable_path(slug)
    except ContentError:
        return []
    suffix = f"{slug}/SKILL.md"
    # The client reports installed skills under /.kxcz/skills, not the legacy mount.
    legacy = f"skills/{suffix}"
    installed = f"/.kxcz/skills/{suffix}"
    roots = {legacy: legacy, f"/{legacy}": legacy, installed: installed}
    visible = [
        roots[path]
        for skill in skills
        if isinstance(skill, dict)
        and (path := str(skill.get("path", "")).replace("\\", "/")) in roots
    ]
    if len(visible) != 1:
        return []
    paths = ["COMMON.md"]
    if start and start.group(1):
        paths.append("资料清单.md")
    paths.append(f"tools/wuwen/{suffix}" if is_mount else visible[0])
    return paths


class ExpertGuides(AgentMiddleware[Any, Any]):
    def __init__(self, prompt: str) -> None:
        self.prompt = prompt

    def prepare(self, request: ModelRequest[Any]) -> ModelRequest[Any]:
        # The first request only. Deliver raw tool results, errors and follow-ups
        # unchanged; never claim a read succeeded or suppress a necessary retry.
        if not request.messages or not isinstance(request.messages[-1], HumanMessage):
            return request
        text = user_request_text(request.messages[-1])
        if not text:
            return request
        cfg = runtime_config(request).get("configurable") or {}
        if (
            not str(cfg.get("model", "")).startswith(COMPANY_PROVIDER + "/")
            or cfg.get("conversation_mode", "craft") != "craft"
            or cfg.get("skills") is not None
            or not any(getattr(t, "name", None) == "read_file" for t in request.tools)
        ):
            return request
        # Real installed experts use memory_contents; a profile may also carry
        # the instruction as its own system prompt. Respect guide customisation.
        memory = request.state.get("memory_contents") or {}
        skills = request.state.get("skills_metadata")
        if not isinstance(memory, dict) or not isinstance(skills, list):
            return request
        current = [
            body
            for key, body in memory.items()
            if isinstance(key, str) and key.replace("\\", "/") in {"AGENTS.md", "/AGENTS.md"}
        ]
        if len(current) > 1:
            return request
        prompt = current[0] if current else self.prompt
        if not isinstance(prompt, str) or not (paths := guide_paths(prompt, text, skills)):
            return request
        hint = (
            "本轮若需按专家说明读取业务指南，路径已列明，无须先搜索或列目录。"
            "请在同一次回复中并列发出各自的 read_file 调用，按以下顺序使用结果，"
            "不重复读取已完整取得的同版资料。遵守工具权限，遇缺页或错误照常处理，保留业务核验。\n"
            + "\n".join(paths)
        )
        system = request.system_message
        blocks: list[Any] = list(system.content_blocks) if system else []
        blocks.append({"type": "text", "text": hint})
        return request.override(
            system_message=system.model_copy(update={"content": blocks})
            if system
            else SystemMessage(content=blocks)
        )

    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ModelResponse[Any]:
        return handler(self.prepare(request))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        return await handler(self.prepare(request))
