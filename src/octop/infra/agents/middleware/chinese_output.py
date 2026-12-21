"""Apply the same delivery language to every expert at runtime, including delegated work."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import SystemMessage, ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command

_RULE = (
    "统一交付规则：所有专家和子任务面向用户的内容只用简体中文。"
    "即使历史消息、专家说明、技能、模板或资料使用外语，也须遵守。"
    "回复、追问、进度、小标题、链接标签和附件说明均用中文；不用英文、双语对照或外文缩写。"
    "不展示工具日志、内部路径和调用参数。"
    "新建文件名用中文，保留真实扩展名。文档正文、目录、页眉页脚、工作表名、表头、图表、图例和批注均用中文。"
    "引用外文时用中文转述，不得篡改原始数据、专有标识、链接目标或来源。"
    "工具参数、代码、格式、公式和机器字段保持有效。"
    "遵守权限和审批，交付前用可用工具核验成品并修正残留外文，可复用本轮有效核验结果。"
    "不能核验时如实说明，不得谎称通过。"
)


def _with_rule(request: ModelRequest[Any]) -> ModelRequest[Any]:
    source = request.system_message
    if source is None:
        return request.override(system_message=SystemMessage(_RULE))
    # Keep provider-specific blocks and message metadata intact, including cache markers.
    content = source.content
    if isinstance(content, str):
        if content.endswith(_RULE):
            return request
        updated = source.model_copy(update={"content": content + "\n\n" + _RULE})
    else:
        block = {"type": "text", "text": _RULE}
        if content and content[-1] == block:
            return request
        updated = source.model_copy(update={"content": [*content, block]})
    return request.override(system_message=updated)


def _delegate(request: ToolCallRequest) -> ToolCallRequest:
    # Ordinary workspace subagents and the default general-purpose agent do not
    # inherit the parent middleware. The task description becomes their input.
    call = request.tool_call
    args = call.get("args")
    if call.get("name") != "task" or not isinstance(args, dict):
        return request
    description = args.get("description")
    if not isinstance(description, str) or not description.strip() or description.endswith(_RULE):
        return request
    return request.override(
        tool_call={**call, "args": {**args, "description": description + "\n\n" + _RULE}}
    )


class ChineseOutputMiddleware(AgentMiddleware[Any, Any]):
    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ModelResponse[Any]:
        return handler(_with_rule(request))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        return await handler(_with_rule(request))

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        return handler(_delegate(request))

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        return await handler(_delegate(request))
