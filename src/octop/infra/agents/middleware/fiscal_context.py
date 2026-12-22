"""Lossless financial evidence around Deep Agents' checkpointed summary event.

Install on the graph's own summarizer. The graph retains the raw checkpoint if a
history write, summary build or downstream call raises before the event commits.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langgraph.config import get_config

from octop.infra.agents.providers.bailian_limits import SPECIFICATIONS

PROOF = "kxcz_fiscal_evidence"
LONG_TASKS = ("多合同", "跨合同", "合同交叉", "跨期对账", "长报告", "经营分析报告", "经营复盘")
FULL_TASKS = ("逐字全文比对", "全文逐条比对", "全文逐字比对")


def work_budget(
    model_id: str, task: str, configured: int | None = None, output: int = 0
) -> int | None:
    spec = SPECIFICATIONS.get(model_id)
    if spec is None:
        return None
    tier = 256_000
    if any(word in task for word in FULL_TASKS):
        tier = spec.context_window
    elif any(word in task for word in LONG_TASKS):
        tier = 512_000
    return max(
        1,
        min(
            tier,
            configured or tier,
            spec.max_input_tokens,
            spec.context_window - max(16_384, min(output, spec.max_output_tokens)),
        ),
    )


def recent_start(messages: Sequence[BaseMessage]) -> int:
    return next(
        (
            i
            for i in range(len(messages) - 1, -1, -1)
            if isinstance(messages[i], HumanMessage)
            and messages[i].additional_kwargs.get("lc_source") != "summarization"
        ),
        0,
    )


def _compact_current_reads(messages: list[BaseMessage]) -> list[BaseMessage]:
    """Share exact repeats only within the turn excluded from summary and archive."""
    start = recent_start(messages)
    if not messages or not isinstance(messages[start], HumanMessage):
        return messages
    result = messages
    reads: dict[tuple[str, str], ToolMessage] = {}
    pending = {}
    for index in range(start + 1, len(messages)):
        message = messages[index]
        if isinstance(message, AIMessage):
            pending = {
                call["id"]: call
                for call in message.tool_calls
                if call.get("id") and call["name"] in {"read_file", "ls", "grep", "glob"}
            }
            continue
        if not isinstance(message, ToolMessage):
            continue
        call = pending.pop(message.tool_call_id, None)
        if not call or call["name"] != message.name:
            continue
        key = (call["name"], json.dumps(call["args"], sort_keys=True, ensure_ascii=False))
        if (
            message.status != "success"
            or message.artifact is not None
            or not isinstance(message.content, str)
            or len(message.content) < 4096
        ):
            reads.pop(key, None)
            continue
        source = reads.get(key)
        if source is None or source.content != message.content:
            reads[key] = message
            continue
        if result is messages:
            result = list(messages)
        result[index] = message.model_copy(
            update={
                "content": f"本次读取结果与本轮工具调用 {source.tool_call_id!r} 的原文完全相同。"
            }
        )
    return result


# Retain literals as written. Original instructions/results remain available beside
# parsed labels, including when a user describes a correction in free prose.
_LABEL = re.compile(
    r"(客户主体|主体|公司名称|期间|币种|单位|含税口径|金额|税率|舍入方式|工作表|单元格|版本|路径)\s*(?:更正为|改为|调整为|为|[：:=])\s*((?:[^，,；;。\n]|(?<=\d),(?=\d{3}(?:\D|$)))+)"
)


def evidence(messages: Sequence[BaseMessage]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for message in messages:
        if message.additional_kwargs.get("lc_source") == "summarization":
            prior = message.additional_kwargs.get(PROOF)
            if prior is not None:
                records.extend(dict(record) for record in prior)
                continue
        record: dict[str, Any] = {"source": message.id, "role": message.type}
        if isinstance(message, HumanMessage):
            record["instruction"] = message.content
            record["fields"] = [
                {"field": m[1], "literal": m[2].strip()} for m in _LABEL.finditer(message.text)
            ]
            if re.search(r"(?:更正为|改为|调整为|应该是|更正[：:]|纠正[：:])", message.text):
                record["correction"] = message.text
        elif isinstance(message, ToolMessage):
            record.update(tool=message.name, call=message.tool_call_id, result=message.content)
            if isinstance(message.artifact, dict) and "kxcz_deliverables" in message.artifact:
                record["file_versions"] = message.artifact["kxcz_deliverables"]
        elif isinstance(message, AIMessage):
            if message.tool_calls:
                record["calls"] = message.tool_calls
            # Keep entire lines with figures or accounting terms, including cell addresses.
            lines = message.text.splitlines()
            record["facts"] = [
                line
                for line in lines
                if any(c.isdigit() for c in line)
                or any(
                    term in line
                    for term in ("公司", "主体", "币", "元", "期间", "税", "舍入", "工作表", "更正")
                )
            ]
        records.append(record)
    # Resolve explicitly labelled fields within their subject, period and cell.
    # A later correction supersedes that field only. Keep every source for audit.
    current: dict[tuple[str, ...], dict[str, Any]] = {}
    scope: dict[str, str] = {}
    for record in records:
        fields = [dict(field) for field in record.get("fields", [])]
        if not fields:
            continue
        labels = {field["field"]: field["literal"] for field in fields}
        subject = labels.get("客户主体") or labels.get("主体") or labels.get("公司名称")
        if subject and subject != scope.get("主体"):
            scope = {"主体": subject}
        scope.update(
            {name: labels[name] for name in ("期间", "工作表", "单元格") if name in labels}
        )
        for field in fields:
            field["scope"] = dict(scope)
            key = tuple(scope.get(k, "") for k in ("主体", "期间", "工作表", "单元格")) + (
                field["field"],
            )
            if key in current and record.get("correction"):
                current[key]["current"] = False
            field["current"] = True
            current[key] = field
        record["fields"] = fields
    correction = next((r for r in reversed(records) if "correction" in r), None)
    for record in records:
        if "correction" in record:
            record["latest_customer_correction"] = record is correction
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for record in records:
        for source in record.get("file_versions", []):
            key = (source.get("producer", ""), source["path"])
            if key in latest:
                latest[key]["current"] = False
            entry = dict(source, current=True)
            record["file_versions"] = [
                entry if other is source else other for other in record["file_versions"]
            ]
            latest[key] = entry
    return records


def _budget(default: int | None) -> int:
    try:
        value = get_config().get("configurable", {}).get("kxcz_work_budget")
    except RuntimeError:
        value = None
    return min(default, value) if default and value else (value or default or 128_000)


def _snapshot_call(call: dict[str, Any], receipts: dict[str, Any]) -> dict[str, Any]:
    if call.get("name") != "write_file":
        return call
    args = call.get("args") or {}
    body = args.get("content")
    if not isinstance(body, str) or len(body) < 4096:
        return call
    path = str(args.get("file_path") or args.get("path") or "").lstrip("/")
    for entry in receipts.get(str(call.get("id") or ""), []):
        if (
            entry.get("path") == path
            and entry.get("digest") == hashlib.sha256(body.encode()).hexdigest()
        ):
            # Keep figures and contextual financial literals directly visible. The
            # immutable receipt identifies the byte-exact rest of the document.
            facts = [
                line
                for line in body.splitlines()
                if re.search(r"[0-9公司主体期间币元税舍入更正表格]", line)
            ]
            replacement = json.dumps({"file": entry, "financial_lines": facts}, ensure_ascii=False)
            if len(replacement) < len(body):
                return {**call, "args": {**args, "content": replacement}}
    return call


def install_protection(mw: Any) -> None:
    if mw is None or getattr(mw, "_kxcz_protected", False):
        return
    original_cutoff = mw._determine_cutoff_index
    original_build = mw._build_new_messages_with_path
    original_effective = mw._get_effective_messages

    def cutoff(messages: list[BaseMessage]) -> int:
        return min(int(original_cutoff(messages)), recent_start(messages))

    def trim(messages: list[BaseMessage], total: int) -> tuple[list[BaseMessage], bool]:
        if total < _budget(mw._get_profile_limits()) * 0.72:
            return messages, False
        result = list(messages)
        seen: dict[tuple[str | None, str], str] = {}
        past = messages[: recent_start(messages)]
        receipts = {
            m.tool_call_id: m.artifact.get("kxcz_deliverables", [])
            for m in past
            if isinstance(m, ToolMessage) and isinstance(m.artifact, dict)
        }
        for i, message in enumerate(past):
            if isinstance(message, AIMessage) and message.tool_calls:
                calls = [_snapshot_call(dict(c), receipts) for c in message.tool_calls]
                if calls != message.tool_calls:
                    result[i] = message.model_copy(update={"tool_calls": calls})

            if (
                isinstance(message, ToolMessage)
                and message.tool_call_id
                and message.status == "success"
                and message.artifact is None
                and isinstance(message.content, str)
                and len(message.content) > 1024
            ):
                key = (message.name, message.content)
                if key in seen:
                    # A summary can replace the prefix between these two reads.
                    # Its evidence records retain call IDs, not message positions.
                    result[i] = message.model_copy(
                        update={
                            "content": f"结果与工具调用 {seen[key]!r} 完全相同，原文见对应返回或财税来源记录。"
                        }
                    )
                else:
                    seen[key] = message.tool_call_id
        return result, result != messages

    def attach(summary: str, messages: list[BaseMessage]) -> str:
        return json.dumps(
            {"summary": summary, "records": evidence(messages)}, ensure_ascii=False, allow_nan=False
        )

    original_sync = mw._create_summary
    original_async = mw._acreate_summary

    async def summarize_async(messages: list[BaseMessage]) -> str:
        return attach(await original_async(messages), messages)

    def build(summary: str, path: str | None) -> list[BaseMessage]:
        if not path:
            raise RuntimeError("财税上下文原始记录保存失败，已保留原会话。")
        payload = json.loads(summary)
        records = payload["records"]
        text = (
            payload["summary"]
            + "\n财税来源记录按时间排列，计算只用对应主体、期间、单元格的有效值；current=false 为历史值，不可用于计算。同一事项以客户最后更正、同名文件以最新回执为准。\n"
            + json.dumps(records, ensure_ascii=False, separators=(",", ":"))
        )
        messages = original_build(text, path)
        messages[0].additional_kwargs[PROOF] = records
        return list(messages)

    sync_media = mw._offload_inline_media
    async_media = mw._aoffload_inline_media

    def require_media(result: Any) -> Any:
        if result[1]:
            raise RuntimeError("附件归档未成功，已保留原会话。")
        return result

    async def media_async(*args: Any) -> Any:
        return require_media(await async_media(*args))

    def check_request(request: Any, error: Exception | None) -> None:
        count = mw._count_tokens(request.messages, request.system_message, request.tools)
        if error or count > _budget(mw._get_profile_limits()) or mw._over_budget(request, count):
            raise ValueError(
                "保留完整客户指令、财税记录和工具返回后仍超限，请拆分任务。"
            ) from error

    def call(request: Any, handler: Any, *, error: Exception | None = None, **kwargs: Any) -> Any:
        check_request(request, error)
        return handler(request), []

    async def acall(
        request: Any, handler: Any, *, error: Exception | None = None, **kwargs: Any
    ) -> Any:
        check_request(request, error)
        return await handler(request), []

    # Compact the outbound view before the first count. The next turn reconstructs
    # history from the unmodified checkpoint, never from a temporary reference.
    mw._get_effective_messages = lambda request: _compact_current_reads(original_effective(request))
    mw._call_with_budget = call
    mw._acall_with_budget = acall
    mw._offload_inline_media = lambda *args: require_media(sync_media(*args))
    mw._aoffload_inline_media = media_async
    mw._should_summarize = lambda messages, total: total >= _budget(mw._get_profile_limits()) * 0.80
    mw._determine_cutoff_index = cutoff
    mw._truncate_args = trim
    mw._create_summary = lambda messages: attach(original_sync(messages), messages)
    mw._acreate_summary = summarize_async
    mw._build_new_messages_with_path = build
    mw._kxcz_protected = True
