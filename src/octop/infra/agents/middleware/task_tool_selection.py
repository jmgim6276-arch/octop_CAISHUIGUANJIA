"""Choose a short, turn-local path from tools the expert already has."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

# Select by the customer's own request, never by tool output or the contents of a file.
_TASKS = (
    (r"合同|协议核对|contract", "核对合同、发票与条款，标明原文位置和缺失项。"),
    (r"发票|票据查重|invoice", "整理票据明细，核对金额、税额与重复项。"),
    (r"制度|报销.*(?:规定|凭证|政策)|expense policy", "只查本次已选制度资料，列出处。"),
    (r"经营月报|经营分析|两期经营|monthly report", "对齐两期口径，核对差异并说明数据依据。"),
)
_EXTERNAL_DISCOVERY = frozenset(
    {
        "tavily_search",
        "brave_search",
        "google_search",
        "kimi_search",
        "searchfree_search",
        "web_fetch",
        "browser_use",
    }
)


def _name(tool: Any) -> str:
    if isinstance(tool, dict):
        return str(tool.get("name") or (tool.get("function") or {}).get("name") or "")
    return str(getattr(tool, "name", ""))


def select_task_tools(request: ModelRequest[Any]) -> ModelRequest[Any]:
    """Rank live tools after permission and knowledge filtering. Never add a tool."""
    latest = next((m for m in reversed(request.messages) if isinstance(m, HumanMessage)), None)
    if latest is None or not request.tools:
        return request
    text = latest.text
    if re.search(r"是什么|怎么用|举例说明|功能介绍|what is|how to use", text, re.I):
        return request
    task = next(
        (i for i, (pattern, _) in enumerate(_TASKS) if re.search(pattern, text, re.I)), None
    )
    if task is None:
        return request
    tools = list(request.tools)
    selected = latest.additional_kwargs.get("octop_composer_context") or {}
    explicit_external = (
        isinstance(selected, dict) and (selected.get("connectors") or selected.get("skills"))
    ) or re.search(r"浏览器|联网|上网|网[页站]|公开资料|https?://|online|website", text, re.I)
    # A request scoped to local material has no need to surface web retrieval.
    local = (
        task == 2
        or latest.additional_kwargs.get("octop_inbound_attachments")
        or re.search(r"我提供的|已上传|根据附件|仅依据|只查|只用", text)
    )
    offline = re.search(
        r"不(?:要|用|需)?联网|无需联网|禁止联网|仅依据|本地离线|do not browse|offline only",
        text,
        re.I,
    )
    if offline or (local and not explicit_external):
        tools = [tool for tool in tools if _name(tool) not in _EXTERNAL_DISCOVERY]

    live = {_name(tool) for tool in tools}
    prior: list[str] = []
    for message in reversed(request.messages):
        if message is latest:
            break
        if isinstance(message, ToolMessage) and message.name and message.status == "success":
            prior.append(message.name)

    rank = ["read_file", "grep", "write_file", "ask_user_question"]
    advice = _TASKS[task][1]
    if task == 2:
        rank = ["search_knowledge", "read_file", "ask_user_question"]
        if "search_knowledge" not in live:
            advice += "知识库检索不可用，若未提供原文，请客户选择资料库或上传制度文件。"
    if (
        task == 1
        and "reconcile_invoice_ledger" in live
        and re.search(r"台账|csv|xlsx|ledger", text, re.I)
    ):
        rank.insert(0, "reconcile_invoice_ledger")
        advice += "仅当核对单份 CSV/XLSX 台账且需要生成 Markdown 时使用台账核对工具。"
    preferred = [name for name in rank if name in live and name not in prior]
    order = {name: index for index, name in enumerate(preferred)}
    tools.sort(key=lambda tool: order.get(_name(tool), len(order)))
    if preferred:
        advice += "按需优先使用 " + "、".join(preferred) + "。"
    advice += (
        "直接使用当前允许的工具和已有材料，复用已完成的结果。仅询问缺失项，"
        "无需客户配置工具。不要绕过停用、拒绝或授权限制。"
        "不要重复外发、提交或支付。执行结果不明时先核实。交付时说明待核实项及产物位置。"
    )
    source = request.system_message
    blocks: list[Any] = list(source.content_blocks) if source else []
    blocks.append({"type": "text", "text": advice})
    system = (
        source.model_copy(update={"content": blocks}) if source else SystemMessage(content=blocks)
    )
    return request.override(tools=tools, system_message=system)


class TaskToolSelectionMiddleware(AgentMiddleware[Any, Any]):
    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ModelResponse[Any]:
        return handler(select_task_tools(request))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        return await handler(select_task_tools(request))
