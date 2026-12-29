"""Choose a short, turn-local path from tools the expert already has."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Collection
from dataclasses import replace
from pathlib import Path
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolCall, ToolMessage
from octop_harness.backends.workspace import BackendWorkspace
from octop_harness.middleware.runtime import runtime_config
from octop_harness.security.models import SecurityPolicy

from octop.infra.agents.threads.business_checks import supporting_facts
from octop.infra.agents.threads.user_request import (
    inline_output,
    plain_text_task,
    user_request_text,
)
from octop.infra.errors import OctopError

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


_DELIVERY_CHECKS = (
    (
        r"缺件|完整率|自我声明",
        "区分总体占比和组内完整率，列各组完整份数、分母和总体完整率。"
        "缺件或地址冲突只列线索和补证办法，证据不足标待核实，即使拒交声明也不能仅凭地址或现有残缺材料推定税收居民身份或报告义务。",
    ),
    (
        r"接单|排期",
        "只给符合正常工时的主方案，除非另有要求，不展开加班、外包或成本门槛。"
        "列明可用工时、全部订单所需总工时和缺口的数值，区分接单和交付。",
    ),
    (
        r"[订定]金(?:额度|(?!额))",
        "沿用用户原词，按约定的条件和时点核算收款，区分预计和已收。"
        "若有顺延，仍按约定判断是否应收。未约定时不推定收款时间，不得提前收或重复收。",
    ),
    (
        r"(?<!非)(?<!不是)接单(?:即|就|时)收[^，。；]{0,12}[订定]金",
        "接单即收时，只按本期接单数计收。顺延未接的订单不得先收，已接仅延期交付的按约定计入。"
        "若按本期接单上限安排，排期和下一步不得改为超额接单或提前预收。",
    ),
    (
        r"成交率|成交额|商机",
        "跟进建议明确一个待核实的客户侧问题，如预算、需求或决策时间。预测不代表成交，不推断获客成本或效率。",
    ),
    (
        r"(?:只|仅)(?:做|作|按|列|看|提供|允许)?(?:分组|各组|组别|总体)?汇总",
        "只在汇总范围内说明顺序与下一步。仅有组别总数无法逐条排序或筛选，缺少投入数据不能判断投入产出效率。",
    ),
    (
        r"(?:不(?:要|得|可|允许)?|禁止|勿)(?:主动|直接)?(?:联系|联络|致电|触达)客户(?!经理)",
        "不联系客户。待核实条件只从获准的内部资料核对，缺失就标待核实。"
        "若限汇总，下一步也只到组别，不逐条安排沟通或建台账。",
    ),
    (
        r"现金流|回款差异",
        "若问毛利率，给出毛利额和毛利率。若比较利润与净现金流，列明差额及原因，写入文件时也要列出。",
    ),
    (
        r"申报.*(?:金额|差额|销售额)|开票清单",
        "按证据编号标来源，只将同口径明细合计与申报总数比较一次。差额不证明原因，核查归期和重复项，不推断漏报来源、票种或栏次。",
    ),
    (
        r"重复记录|去重|疑似重复|重复报销",
        "只计每组超出保留行的行数和金额，列去重前后行数和金额。只在副本标记，保留行勿删。"
        "不能仅凭支付状态认定重复。未核实付款凭证，不认定已付、多付或建议追回。",
    ),
    (
        r"净收益|总毛利",
        "比较方案时先报较优项与差额或持平，再列计算。表中单列差额和比较方向。"
        "不得仅凭成本或测算收益给出风险排序。",
    ),
    (
        r"合同.*替换文字|替换条款|修订条款|改写条款",
        "涉及价税时单列税额、含税总价和差额。只改指定内容，给可直接粘贴的条款。"
        "付款节点逐字保留，不把签约、验收时付款改成事后付款。未给付款主体就省略主语。"
        "不擅加条件、日期、账期、义务或占位符。",
    ),
    (
        r"报价.*(?:回应|话术)|时间价值",
        "回应和跟进问题均不得编造客户原话、偏好或经历。客户认可单位成本不等于认可预计节省的时长。"
        "跟进问题以原测算期间核实实际耗时，不擅自缩短验证周期或臆定试跑时长。区分客户陈述与我方估算。时间价值不代表现金收益，不擅加含税口径、费用、止损线或承诺。",
    ),
    (
        r"阶段.*(?:交付|验收|收款)",
        "按所问逐阶段列数量、工期、交付物、可检查的验收标准及收款金额，列合计，核对分项加总。",
    ),
)


def _with_advice(request: ModelRequest[Any], tools: list[Any], advice: str) -> ModelRequest[Any]:
    source = request.system_message
    blocks: list[Any] = list(source.content_blocks) if source else []
    blocks.append({"type": "text", "text": advice})
    system = (
        source.model_copy(update={"content": blocks}) if source else SystemMessage(content=blocks)
    )
    return request.override(tools=tools, system_message=system)


def _numeric_guidance(text: str) -> str:
    facts = supporting_facts(text)
    return (
        "本轮按直接给出的数字复算，首句、正文、文件和后续建议均用同一口径。" + facts
        if facts
        else ""
    )


def _direct_check(request: ModelRequest[Any], latest: HumanMessage, text: str) -> ModelRequest[Any]:
    """A plain first question can use arithmetic without opting into offline delivery."""
    if (
        len(request.messages) != 1
        or not plain_text_task(latest, text)
        or getattr(request, "tool_choice", None) not in (None, "auto")
        or getattr(request, "response_format", None) is not None
        or re.search(
            r"上文|上次|前文|之前|前面|记忆|历史|参考资料|文件|明细表|数据源|工作区|联网|上网|检索|搜索|浏览器|"
            r"依据原|原表|原合同|调取|查询|系统里|台账|账本|补充资料|政策|法规|资料库|另有条件|网络",
            text,
        )
        or not (advice := _numeric_guidance(text))
    ):
        return request
    cfg = runtime_config(request).get("configurable") or {}
    if (
        cfg.get("skills") is not None
        or cfg.get("mcp_servers")
        or cfg.get("conversation_mode", "craft") != "craft"
    ):
        return request
    return _with_advice(request, request.tools, advice)


def _inline_mode(request: ModelRequest[Any], latest: HumanMessage, text: str) -> str:
    mode = inline_output(latest, text)
    if mode.startswith("outputs/") and not any(_name(t) == "write_file" for t in request.tools):
        mode = ""
    if mode:
        cfg = runtime_config(request).get("configurable") or {}
        if (
            cfg.get("conversation_mode", "craft") != "craft"
            or cfg.get("skills") is not None
            or cfg.get("mcp_servers")
        ):
            mode = ""
    return mode if getattr(request, "tool_choice", None) in (None, "auto") else ""


def _requested_path(
    original: ModelRequest[Any], selected: ModelRequest[Any], response: ModelResponse[Any]
) -> ModelResponse[Any]:
    """Use the user's exact single target before normal validation and approval."""
    if (
        selected is original
        or not isinstance(response, ModelResponse)
        or len(response.result) != 1
        or not any(_name(t) == "write_file" for t in selected.tools)
    ):
        return response
    message = response.result[0]
    if (
        not isinstance(message, AIMessage)
        or message.invalid_tool_calls
        or len(message.tool_calls) != 1
    ):
        return response
    call = message.tool_calls[0]
    args = call["args"]
    if call["name"] != "write_file" or set(args) != {"file_path", "content"}:
        return response
    human = next((m for m in reversed(original.messages) if isinstance(m, HumanMessage)), None)
    if not human:
        return response
    target = _inline_mode(original, human, user_request_text(human, original))
    if not target.startswith("outputs/") or args["file_path"] != "/root/" + target:
        return response
    # The model sometimes prepends a fictitious Linux home. Do not take the
    # basename of any other path, grant a tool, or invoke a file operation here.
    fixed = {**call, "args": {**args, "file_path": target}}
    updated = message.model_copy(update={"tool_calls": [fixed]})
    return replace(response, result=[updated])


def select_task_tools(request: ModelRequest[Any], *, adviser: bool = False) -> ModelRequest[Any]:
    """Rank live tools after permission and knowledge filtering. Never add a tool."""
    latest = next((m for m in reversed(request.messages) if isinstance(m, HumanMessage)), None)
    if latest is None:
        return request
    text = user_request_text(latest, request)
    if not adviser and re.search(r"是什么|怎么用|举例说明|功能介绍|what is|how to use", text, re.I):
        return request
    if not request.tools:
        return request if adviser else _direct_check(request, latest, text)
    mode = _inline_mode(request, latest, text)
    if mode:
        allowed = {"read_file", "ask_user_question", "calculator", "calculate"}
        if mode != "chat":
            allowed.update(("write_file", "edit_file"))
        tools = [t for t in request.tools if _name(t) in allowed]
        if adviser:
            # Preserve explicit source and delivery limits without adding canned advice.
            return request.override(tools=tools)
        advice = (
            "只按本轮给出的事实和用户指定口径作答。首句直接说清用户最先要的结论和数字，不用标题开场。"
            "计算依据简列一次即可。不补造条件，不延伸到题目之外，不在结尾追加邀约。以下检查只适用于用户所问内容。"
            "核算过程、给出的建议与最终数字必须自洽。"
        )
        if mode != "chat":
            advice += (
                f"仅在允许且本轮尚未写入成功时用 write_file，文件相对路径为 {mode} ，不得添加任何前缀。"
                "写入被拒不得绕过。格式或内容检查未通过时按错误提示修正后再交付，不可宣称已经保存。"
                "文件独立列全所问结果、计算口径、原因和建议。"
                "写入成功后按要求回复。聊天简答首句报齐指定结论和数字，不复述题目或文件正文，未要求不报路径。"
            )
        advice += "".join(note for pattern, note in _DELIVERY_CHECKS if re.search(pattern, text))
        advice += _numeric_guidance(text)
        return _with_advice(request, tools, advice)
    if not adviser:
        request = _direct_check(request, latest, text)
    task = next(
        (i for i, (pattern, _) in enumerate(_TASKS) if re.search(pattern, text, re.I)), None
    )
    if task is None and not adviser:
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

    if adviser or task is None:
        return request.override(tools=tools)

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
    return _with_advice(request, tools, advice)


_COMMAND_TOOLS = frozenset({"execute", "execute_shell_command"})


def _listing_path(command: str, workspace: BackendWorkspace) -> str | None:
    """Translate one workspace listing to a native ls path. Never run the command."""
    match = re.fullmatch(
        r"(?:ls(?: +-[laAh1]+)*|(?i:dir(?: +/[ab])*|Get-ChildItem(?: +-(?:Name|Force))*))"
        r"""(?: +(?P<path>[\w./\\-]+|"[\w./\\ -]+"|'[\w./\\ -]+'))?""",
        command.strip(" "),
    )
    if not match or getattr(workspace.backend, "virtual_mode", False) is not True:
        return None
    path = (match["path"] or ".").strip("\"'").replace("\\", "/")
    if not path.strip() or path.startswith(("/", "-")) or ".." in path:
        return None
    mount = getattr(workspace.backend, "cwd", None)
    if mount is None:
        return None
    target = workspace.workspace_dir / path
    if target.resolve() != target:
        return None
    fragment = target.relative_to(Path(mount).resolve()).as_posix()
    return "/" if fragment == "." else "/" + fragment


class TaskToolSelectionMiddleware(AgentMiddleware[Any, Any]):
    def __init__(
        self,
        *,
        workspace: BackendWorkspace | None = None,
        security: SecurityPolicy | None = None,
        disabled_tools: Callable[[], Collection[str]] | None = None,
        adviser: bool = False,
    ) -> None:
        self.adviser = adviser
        self.workspace = workspace
        self.disabled_tools = disabled_tools
        self.security = security

    def _native_listing(self, call: ToolCall, tools: set[str]) -> ToolCall:
        name, args = call["name"], call["args"]
        if (
            name not in _COMMAND_TOOLS
            or name not in tools
            or "ls" not in tools
            or set(args) - {"command", "timeout"}
            or not isinstance(args.get("command"), str)
            or self.workspace is None
            or self.disabled_tools is None
            or self.security is None
            or self.security.hitl.enabled
            or (self.security.tool_guard.enabled and self.security.tool_guard.mode != "warn")
        ):
            return call
        try:
            path = _listing_path(args["command"], self.workspace)
            if path and not {name, "ls"}.intersection(self.disabled_tools()):
                return {**call, "name": "ls", "args": {"path": path}}
        except (OSError, ValueError, RuntimeError, OctopError):
            # Ambiguous mount or agent shutting down. Leave normal approval in place.
            pass
        return call

    def _normalize_calls(
        self, request: ModelRequest[Any], selected: ModelRequest[Any], response: ModelResponse[Any]
    ) -> ModelResponse[Any]:
        response = _requested_path(request, selected, response)
        if not isinstance(response, ModelResponse) or len(response.result) != 1:
            return response
        message = response.result[0]
        if (
            not isinstance(message, AIMessage)
            or message.invalid_tool_calls
            or not any(c["name"] in _COMMAND_TOOLS for c in message.tool_calls)
            or getattr(selected, "tool_choice", None) not in (None, "auto")
        ):
            return response
        config = runtime_config(selected).get("configurable") or {}
        if config.get("conversation_mode", "craft") != "craft":
            return response
        # Never switch tools after a rejection in this user turn. Some command
        # guards omit the tool name, so treat an anonymous error conservatively.
        for event in reversed(selected.messages):
            if isinstance(event, HumanMessage):
                break
            if (
                isinstance(event, ToolMessage)
                and event.status == "error"
                and (event.name in (None, "ls") or event.name in _COMMAND_TOOLS)
            ):
                return response
        tools = {_name(t) for t in selected.tools}
        calls = [self._native_listing(call, tools) for call in message.tool_calls]
        if calls == message.tool_calls:
            return response
        return replace(response, result=[message.model_copy(update={"tool_calls": calls})])

    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ModelResponse[Any]:
        selected = select_task_tools(request, adviser=self.adviser)
        return self._normalize_calls(request, selected, handler(selected))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        selected = select_task_tools(request, adviser=self.adviser)
        return self._normalize_calls(request, selected, await handler(selected))
