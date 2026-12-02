"""Keep self-contained, explicitly offline financial reports on a short tool path."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

_OUTPUT = re.compile(
    r"(?:^|[\s`（(：:])(/?outputs/[^\s`，。；;（）()]+?\.md)(?=[\s`，。；;（）()]|$)", re.I
)


def offline_report_path(text: str) -> str | None:
    if not any(word in text for word in ("报告", "经营分析", "复盘")):
        return None
    if not any(
        word in text for word in ("不要查询外部资料", "无需联网", "不联网", "仅依据给定数据")
    ):
        return None
    if any(word in text for word in ("附件", "inbound/", "另存", "待办工具", "浏览器", "子专家")):
        return None
    paths = [match.group(1) for match in _OUTPUT.finditer(text)]
    if len(paths) != 1 or ".." in paths[0] or text.lower().count("outputs/") != 1:
        return None
    return paths[0].lstrip("/")


def report_tools(request: ModelRequest[Any]) -> ModelRequest[Any]:
    human = next((m for m in reversed(request.messages) if isinstance(m, HumanMessage)), None)
    if human is None or not isinstance(human.content, str):
        return request
    target = offline_report_path(human.content)
    if not target:
        return request
    verified = False
    for msg in reversed(request.messages):
        if msg is human:
            break
        if (
            isinstance(msg, ToolMessage)
            and msg.additional_kwargs.get("kxcz_verified_output") == target
        ):
            verified = True
            break
    # Calculations, input checks, corrections, and user interaction stay available.
    # The report already has a declared destination, scope and evidence.
    unnecessary = {
        "write_todos",
        "task",
        "ls",
        "glob",
        "browser_use",
        "searchfree_search",
        "web_search",
        "web_fetch",
    }
    tools = [tool for tool in request.tools if getattr(tool, "name", "") not in unnecessary]
    if verified:
        source = request.system_message
        blocks: list[Any] = list(source.content_blocks) if source else []
        blocks.append(
            {
                "type": "text",
                "text": "交付回执：本轮报告已保存并生成校验快照。无需为确认文件存在、字数或传送附件而读回或执行命令。若本轮要求均已满足，直接回复；发现具体数字或引用问题时仍应修正。",
            }
        )
        return request.override(tools=tools, system_message=SystemMessage(content=blocks))
    return request.override(tools=tools) if len(tools) != len(request.tools) else request


class FinancialReportMiddleware(AgentMiddleware[Any, Any]):
    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ModelResponse[Any]:
        return handler(report_tools(request))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        return await handler(report_tools(request))
