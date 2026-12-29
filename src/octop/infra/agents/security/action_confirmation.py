"""Per-call confirmation for operations with an external or destructive effect.

The optional HITL policy and its thread allowlist still handle ordinary tools.
Sensitive actions get a separate approval bound to the graph checkpoint.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Awaitable, Callable, Iterable
from typing import Annotated, Any, NotRequired
from urllib.parse import urlsplit

from langchain.agents.middleware.types import AgentMiddleware, AgentState, PrivateStateAttr
from langchain_core.messages import AIMessage, ToolCall, ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command, interrupt

_EFFECTS = {
    "登录或授权后将使用对应账号的权限": {
        "login",
        "logon",
        "signin",
        "authenticate",
        "authorize",
        "oauth",
        "登录",
        "授权",
    },
    "付款或转账可能扣减账户余额": {
        "pay",
        "payment",
        "charge",
        "transfer",
        "checkout",
        "remit",
        "refund",
        "付款",
        "支付",
        "转账",
    },
    "正式提交后可能产生业务记录": {"submit", "declare", "declaration", "filing", "申报", "提交"},
    "发送后对方可查看相关内容": {
        "send",
        "publish",
        "share",
        "forward",
        "reply",
        "upload",
        "post",
        "invite",
        "发送",
        "外发",
        "上传",
    },
    "删除后原有内容可能无法恢复": {"delete", "trash", "remove", "drop", "purge", "revoke", "删除"},
    "本次操作会写入或修改数据": {
        "edit",
        "overwrite",
        "replace",
        "update",
        "write",
        "patch",
        "put",
        "create",
        "append",
        "修改",
        "覆盖",
    },
}
_CORE = {
    "delete",
    "edit_file",
    "write_file",
    "write_env_file",
    "execute",
    "execute_shell_command",
    "browser_use",
    "mobile_tap",
    "acp_runner",
    "send_file_to_user",
    "cronjob_create",
    "cronjob_update",
    "cronjob_delete",
    "cronjob_run_now",
}
_BROWSER_READS = {
    "navigate",
    "goto",
    "new_tab",
    "dom_tree",
    "hover",
    "scroll",
    "scroll_up",
    "scroll_down",
    "list_tabs",
    "switch_tab",
    "screenshot",
    "snapshot",
    "start",
}
_READS = {
    "get",
    "read",
    "check",
    "search",
    "list",
    "find",
    "query",
    "lookup",
    "status",
    "preview",
    "help",
    "fetch",
    "查询",
    "搜索",
}
# Workspace listings are converted to the native read tool before approval.
# An unmatched ls/dir (including in nested tasks) must not fall through to a shell.
_SIMPLE_COMMAND = re.compile(r"(?:pwd|whoami|date /t|time /t|python(?:3)? --version)", re.I)
_AGENTLY_PREVIEW = re.compile(r"(?:^|_)agently_(?:send|forward|reply|trash|delete)$")
_REVIEW_FIELDS = (
    "to",
    "recipient",
    "cc",
    "bcc",
    "amount",
    "currency",
    "subject",
    "id",
    "file_path",
    "path",
    "filename",
    "ref",
    "tab_id",
    "order_id",
    "job_id",
    "period",
    "tax_period",
    "x",
    "y",
)
_EVIDENCE_FIELDS = (
    "provider",
    "action",
    "keyword",
    "document_id",
    "document_number",
    "offset",
    "area",
    "tax",
    "start_date",
    "end_date",
)
_OPPORTUNITY_FIELDS = (
    "action",
    "provider",
    "company",
    "sections",
    "page_limit",
    "period",
    "area_code",
)
# Subgraphs inherit interrupt_on but not the custom middleware chain. The prefix
# allows the host to mark and redact their native LangChain requests at ingress.
_NESTED_PREFIX = "[kxcz:confirm] "


def _words(value: str) -> set[str]:
    return set(
        re.findall(r"[a-z]+|[\u4e00-\u9fff]+", re.sub(r"([a-z])([A-Z])", r"\1_\2", value).lower())
    )


def _summary(name: str, args: dict[str, Any], reason: str) -> dict[str, Any]:
    # Only summary fields leave the graph. Never forward the token, command body,
    # typed text, file contents, or plugin-specific credentials to the review UI.
    safe: dict[str, str] = {}
    fields: tuple[str, ...] = _EVIDENCE_FIELDS if name == "expert_evidence" else _REVIEW_FIELDS
    if name == "manage_opportunities":
        fields = _OPPORTUNITY_FIELDS
    for key in fields:
        value = args.get(key)
        if isinstance(value, list):
            if name == "manage_opportunities" and key == "sections":
                from octop.infra.opportunities.qxy_insight import SECTIONS

                value = [SECTIONS.get(k, "无效项目") for k in value if isinstance(k, str)]
            value = ", ".join(v for v in value if isinstance(v, str))
        if isinstance(value, str | int | float) and str(value).strip():
            text = " ".join(str(value).split())
            safe[key] = text if len(text) <= 240 else text[:230] + "…（已截断）"
    if name == "browser_use":
        url = args.get("url") or args.get("target_url") or args.get("href")
        if isinstance(url, str):
            try:
                domain = urlsplit(url).hostname
            except ValueError:
                domain = None
            if domain:
                safe["domain"] = domain
    target = " · ".join(safe.values()) or name
    return {
        "name": name,
        "args": safe,
        "description": f"{reason}。请核对「{target}」。",
        "requires_confirmation": True,
    }


def normalize_nested_action(action: dict[str, Any]) -> dict[str, Any]:
    """Adapt mandatory fallback interrupts from subagents with stock middleware."""
    description = action.get("description")
    if not isinstance(description, str) or not description.startswith(_NESTED_PREFIX):
        return action
    return {
        "name": action.get("name") or "tool",
        "args": {},
        "description": description.removeprefix(_NESTED_PREFIX),
        "requires_confirmation": True,
    }


class ActionPolicy:
    def __init__(
        self,
        workspace: Any,
        plugin_tools: Iterable[Any] = (),
        *,
        can_create: Callable[[str], bool] | None = None,
    ) -> None:
        self._workspace = workspace
        self._can_create = can_create
        self._plugins = {str(t.name) for t in plugin_tools}

    def reason(self, name: str, args: dict[str, Any]) -> str | None:
        if name == "manage_opportunities":
            action = args.get("action")
            if action in ("collect_start", "collect_status", "collect_result"):
                operation = {
                    "collect_start": "核验企业并发起进销发票、申报及财报采集，最多 2 次业务请求",
                    "collect_status": "查询一次采集状态",
                    "collect_result": "查询采集状态并取进销发票、申报及财报统计，最多 3 次业务请求",
                }[action]
                warning = (
                    "重新提交可能重复计费，请确认已核对上次订单。" if args.get("resubmit") else ""
                )
                return f"{warning}将向企享云发送本户税号，{operation}，可能计费。请确认已获本户该月授权"
            if action in ("public_search", "public_changes", "public_diligence"):
                supplement = args.get("provider") == "qcc-open"
                provider = "企查查" if supplement else "企享云"
                warning = "补查前请确认企享云缺少所需能力。" if supplement else ""
                scope = {
                    "public_search": "只查一次名称候选",
                    "public_changes": "核验主体并按批准页数查变更，默认 1 页",
                    "public_diligence": "核验主体一次并按所选项目各查一页",
                }[action]
                return f"{warning}将向{provider}发送企业名称或信用代码，{scope}，可能计费"
            return None
        if name == "expert_evidence":
            if args.get("action") in ("sources", "review"):
                return None
            return "将向外部知识服务发送查询条件，可能计费，请确认不含客户资料"
        if name in {"ask_user_question", "write_todos"}:
            return None
        if name == "write_file":
            path = args.get("file_path") or args.get("path")
            try:
                if (
                    isinstance(path, str)
                    and path
                    and (self._can_create is None or self._can_create(path))
                    and not self._workspace.exists(path)
                ):
                    return None
            except (ValueError, OSError, RuntimeError):
                pass  # Unknown target. Never infer a new file when the probe fails.
            return "写入可能覆盖已有文件"
        if name in {"edit_file", "write_env_file"}:
            return "修改后原有文件内容将发生变化"
        if name in {"execute", "execute_shell_command"}:
            command = str(args.get("command") or "").strip()
            if _SIMPLE_COMMAND.fullmatch(command):
                return None
            executable = re.match(r"^[\w.-]{1,40}(?:\s|$)", command)
            program = f"「{executable.group().strip()}」" if executable else ""
            return f"运行{program}命令可能修改文件或对外传输数据"
        if name == "browser_use":
            action = str(args.get("action", "")).strip().lower()
            if action in {"navigate", "goto", "new_tab"}:
                url = str(
                    args.get("url")
                    or args.get("target_url")
                    or args.get("href")
                    or args.get("query")
                    or args.get("link")
                    or args.get("address")
                    or ""
                )
                if not url.lower().startswith(("http://", "https://")):
                    return "网页目标未明确，打开后可能执行操作"
                if _words(url) & {
                    "login",
                    "signin",
                    "oauth",
                    "authorize",
                    "pay",
                    "submit",
                    "checkout",
                }:
                    return "即将打开登录、授权或交易页面"
            if action in _BROWSER_READS:
                return None
            label = {"click": "点击", "type": "输入", "eval_js": "执行脚本"}.get(action, "交互")
            return f"网页{label}可能登录、付款或提交表单"
        if name == "mobile_tap":
            return "点击手机屏幕可能付款或提交表单"
        if name in {"acp_runner", "cronjob_run_now"}:
            return "启动其他任务可能写入文件或对外发送数据"
        if _AGENTLY_PREVIEW.search(name) and not str(args.get("confirmation_token") or "").strip():
            # The first call only requests a preview from Agent Mail.
            return None
        operation = " ".join(str(args.get(k) or "") for k in ("action", "operation", "method"))
        if name == "dws" or name.endswith("_dws"):
            operation += " " + str(args.get("args", "")).split(" --", 1)[0]
        words = _words(name + " " + operation)
        if words & _READS and words & {"payment", "declaration", "filing", "login"}:
            words -= {"payment", "declaration", "filing", "login"}
        for reason, verbs in _EFFECTS.items():
            if words & verbs:
                return reason
        if name in self._plugins and not words & _READS:
            return "此插件未提供可识别的只读操作"
        return None

    def merge_interrupts(
        self, existing: dict[str, Any] | None, *, names: set[str] | None = None
    ) -> dict[str, Any]:
        """Ordinary HITL must not prompt twice for a single protected call."""
        existing = existing or {}
        merged = dict(existing)
        for name in names if names is not None else _CORE | self._plugins | existing.keys():
            if name == "ask_user_question":
                continue
            original = existing.get(name)
            entry = dict(original) if isinstance(original, dict) else {}

            def when(req: Any, *, tool: str = name, rule: Any = original) -> bool:
                call = getattr(req, "tool_call", None)
                if call and self.reason(tool, call.get("args") or {}):
                    # Ordinary agent: the action middleware handles this call.
                    # Nested graph: ask even when the thread allows all.
                    return "action_review" not in getattr(req, "state", {})
                if not rule:
                    return False
                predicate = rule.get("when") if isinstance(rule, dict) else None
                return bool(predicate(req)) if predicate else True

            description = entry.get("description")

            def describe(
                call: ToolCall,
                state: Any,
                runtime: Any,
                *,
                original_description: Any = description,
            ) -> str:
                reason = self.reason(call["name"], call["args"])
                if reason:
                    return _NESTED_PREFIX + str(
                        _summary(call["name"], call["args"], reason)["description"]
                    )
                if callable(original_description):
                    return str(original_description(call, state, runtime))
                return str(original_description or f"Tool: {call['name']}\nArgs: {call['args']}")

            entry.setdefault("allowed_decisions", ["approve", "reject"])
            merged[name] = {**entry, "when": when, "description": describe}
        return merged


class _ActionState(AgentState[Any]):
    action_review: NotRequired[Annotated[dict[str, dict[str, Any]], PrivateStateAttr]]


def _fingerprint(call: ToolCall) -> str:
    serialized = json.dumps(
        [call.get("id"), call["name"], call["args"]], sort_keys=True, ensure_ascii=False
    )
    return hashlib.sha256(serialized.encode()).hexdigest()


def _pending_calls(state: _ActionState) -> list[ToolCall]:
    finished: set[str] = set()
    for message in reversed(state["messages"]):
        if isinstance(message, ToolMessage):
            finished.add(message.tool_call_id)
        if isinstance(message, AIMessage):
            return [call for call in message.tool_calls if call.get("id") not in finished]
    return []


class ActionPlanMiddleware(AgentMiddleware[_ActionState, Any]):
    """Capture effectful calls once, before LangGraph enters the replayable interrupt."""

    state_schema = _ActionState

    def __init__(self, policy: ActionPolicy) -> None:
        self.policy = policy

    def before_model(self, state: _ActionState, runtime: Any) -> dict[str, Any]:
        # No approval survives the next model response, even with repeated call IDs.
        return {"action_review": {}}

    def after_model(self, state: _ActionState, runtime: Any) -> dict[str, Any]:
        review = {}
        writes: set[str] = set()
        for call in _pending_calls(state):
            name, args = call["name"], call["args"]
            reason = self.policy.reason(name, args)
            if name == "write_file":
                path = (
                    str(args.get("file_path") or args.get("path") or "")
                    .replace("\\", "/")
                    .casefold()
                )
                if path in writes:
                    reason = "同一批次重复写入可能覆盖前一份文件"
                writes.add(path)
            if reason:
                review[_fingerprint(call)] = _summary(name, args, reason)
        return {"action_review": review}


class ActionConfirmationMiddleware(AgentMiddleware[_ActionState, Any]):
    """Review the checkpointed calls as one batch and return explicit rejection messages."""

    state_schema = _ActionState

    def __init__(self, policy: ActionPolicy) -> None:
        self.policy = policy

    def after_model(self, state: _ActionState, runtime: Any) -> dict[str, Any] | None:
        plan = state.get("action_review") or {}
        if not plan:
            return None
        calls = [call for call in _pending_calls(state) if _fingerprint(call) in plan]
        if len(calls) != len(plan):
            raise ValueError("The pending actions have changed. Run the task again.")
        response = interrupt(
            {
                "action_requests": [plan[_fingerprint(call)] for call in calls],
                "review_configs": [
                    {"action_name": call["name"], "allowed_decisions": ["approve", "reject"]}
                    for call in calls
                ],
            }
        )
        decisions = response.get("decisions") if isinstance(response, dict) else None
        if not isinstance(decisions, list) or len(decisions) != len(calls):
            raise ValueError("Each protected action requires a separate decision.")
        rejected = []
        approved: dict[str, dict[str, Any]] = {}
        for call, decision in zip(calls, decisions, strict=True):
            kind = decision.get("type") if isinstance(decision, dict) else None
            if kind == "approve":
                approved[_fingerprint(call)] = {}
            elif kind == "reject":
                rejected.append(
                    ToolMessage(
                        name=call["name"],
                        tool_call_id=str(call.get("id") or ""),
                        status="error",
                        content="User declined this action. Do not retry or use an alternative tool to perform it. "
                        + str(decision.get("message") or ""),
                    )
                )
            else:
                raise ValueError("Only approve or reject is allowed for protected actions.")
        return {"action_review": approved, "messages": rejected}

    def _blocked(self, request: ToolCallRequest) -> ToolMessage | None:
        call = request.tool_call
        approved = request.state.get("action_review")
        if approved and _fingerprint(call) in approved:
            return None
        if not self.policy.reason(call["name"], call["args"]):
            return None
        # A new target became an overwrite while the task was paused, or a call
        # was rewritten after review. Do not apply a different action silently.
        return ToolMessage(
            name=call["name"],
            tool_call_id=str(call.get("id") or ""),
            status="error",
            content="Action or destination changed before execution. No action taken. Request a fresh review.",
        )

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        return self._blocked(request) or handler(request)

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        return self._blocked(request) or await handler(request)
