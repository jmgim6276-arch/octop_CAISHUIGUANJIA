"""Keep self-contained, explicitly offline financial reports on a short tool path."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from octop_harness.middleware.runtime import runtime_config

from octop.infra.agents.middleware.turn_policy import short_report_model
from octop.infra.company_accounts.model_client import COMPANY_PROVIDER

_OUTPUT = re.compile(
    r"(?:^|保存为|写入|[\s`（(：:])(/?outputs/[^\s`，。；;（）()]+?\.md)(?=[\s`，。；;（）()]|$)",
    re.I,
)


def offline_report_path(text: str) -> str | None:
    if not any(word in text for word in ("报告", "经营分析", "复盘")):
        return None
    if re.search(
        r"(?<![a-zA-Z0-9_])(?:ls|glob|task|write_todos|browser_use|searchfree_search|web_search|web_fetch)(?![a-zA-Z0-9_])"
        r"|查找|搜索|搜集|列[出举]|遍历|扫描|查阅|文件夹|读取.{0,12}(?:文件|资料|材料)"
        r"|\.(?:csv|xlsx?|docx?|pdf|txt|json)\b",
        text,
        re.I,
    ):
        return None
    if not any(
        word in text
        for word in (
            "不要查询外部资料",
            "无需联网",
            "不联网",
            "禁止联网",
            "请勿联网",
            "仅依据给定数据",
        )
    ):
        return None
    if any(
        word in text
        for word in (
            "附件",
            "inbound/",
            "另存",
            "待办工具",
            "浏览器",
            "子专家",
            "工作区",
            "目录",
            "并行",
            "子任务",
            "回读",
            "重新读取",
            "重新打开",
            "联网核实",
            "查阅文件",
        )
    ):
        return None
    paths = [match.group(1) for match in _OUTPUT.finditer(text)]
    if len(paths) != 1 or ".." in paths[0] or text.lower().count("outputs/") != 1:
        return None
    return paths[0].lstrip("/")


def report_tools(
    request: ModelRequest[Any], *, restrict_tools: bool = True, config: dict[str, Any] | None = None
) -> ModelRequest[Any]:
    human = next((m for m in reversed(request.messages) if isinstance(m, HumanMessage)), None)
    if (
        human is None
        or not isinstance(human.content, str)
        or human.additional_kwargs.get("lc_source") == "summarization"
    ):
        return request
    target = offline_report_path(human.content)
    if not target:
        return request
    verified = False
    evidence = ""
    for msg in reversed(request.messages):
        if msg is human:
            break
        if isinstance(msg, ToolMessage):
            # A failed correction or a newer output invalidates an older delivery hint.
            verified = (
                msg.status == "success"
                and msg.additional_kwargs.get("kxcz_verified_output") == target
            )
            length = msg.additional_kwargs.get("kxcz_verified_chars")
            if verified and type(length) is int and length > 0:
                evidence = f"磁盘快照与本次写入正文一致，非空白字符共{length}个（含标点和 Markdown 标记）。"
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
    tools = request.tools
    if restrict_tools:
        tools = [tool for tool in tools if getattr(tool, "name", "") not in unnecessary]
    if verified or request.system_message:
        source = request.system_message
        blocks: list[Any] = list(source.content_blocks) if source else []
        hint = (
            f"交付回执：本轮指定报告已保存并生成校验快照。{evidence}"
            "仍须核对本轮写入内容和业务数据。没有具体差异时，按用户要求简答，勿复述整篇报告，"
            "无需为确认文件存在、字数或传送附件而读回、重写或执行命令。发现问题仍须修正。"
            if verified
            else "单份离线报告已有保存位置。完成要求的资料读取后，直接核对口径、关键计算和交付项，"
            "按要求控制篇幅，表格精简，勿自行增加考核指标或将推断当作事实。尽量一次写入指定报告。"
            "保留已有文件和修改权限检查，发现遗漏或错误时按需补查、修正。"
        )
        blocks.append({"type": "text", "text": hint})
        message = (
            source.model_copy(update={"content": blocks})
            if source
            else SystemMessage(content=blocks)
        )
        model = short_report_model(request, config, human.content) if config else request.model
        return request.override(tools=tools, system_message=message, model=model)
    return request.override(tools=tools) if len(tools) != len(request.tools) else request


class FinancialReportMiddleware(AgentMiddleware[Any, Any]):
    def __init__(self, *, restrict_tools: bool = True) -> None:
        self.restrict_tools = restrict_tools

    def prepare(self, request: ModelRequest[Any]) -> ModelRequest[Any]:
        config = runtime_config(request).get("configurable") or {}
        if (
            not str(config.get("model", "")).startswith(COMPANY_PROVIDER + "/")
            or config.get("conversation_mode", "craft") != "craft"
        ):
            return request
        return report_tools(request, restrict_tools=self.restrict_tools, config=config)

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
