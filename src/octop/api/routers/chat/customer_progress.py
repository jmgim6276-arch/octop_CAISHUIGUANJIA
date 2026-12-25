"""Project customer-visible progress without altering provider or checkpoint messages."""

from __future__ import annotations

from typing import Any

from octop.infra.agents.threads.document_language import localize_comparisons, visible_prose
from octop.infra.agents.threads.manuscript import public_manuscripts


def _client(server: Any) -> bool:
    settings = getattr(getattr(server, "services", None), "config", None)
    return getattr(settings, "company_auth_mode", None) == "client"


def _usage_only(message: Any) -> dict[str, Any]:
    """The dashboard reads context size and decision savings from graph states."""

    def field(key: str) -> Any:
        return message.get(key) if isinstance(message, dict) else getattr(message, key, None)

    result = {"id": field("id"), "usage_metadata": field("usage_metadata")}
    extra = field("additional_kwargs")
    ctx = extra.get("context_usage") if isinstance(extra, dict) else None
    if isinstance(ctx, dict) and "decision_saved" in ctx:
        result["additional_kwargs"] = {"context_usage": {"decision_saved": ctx["decision_saved"]}}
    if entries := public_manuscripts(extra):
        result.setdefault("additional_kwargs", {})["kxcz_deliverables"] = entries
    return result


class CustomerProgress:
    """One per connection or approval stream. A single indicator per speaker and step."""

    def __init__(self, server: Any) -> None:
        self.enabled = _client(server)
        self._active: set[tuple[str, str]] = set()

    def __call__(self, frame: dict[str, Any]) -> dict[str, Any] | None:
        if not self.enabled:
            return frame
        kind = frame.get("type")
        if kind in ("state_update", "state_snapshot"):
            data = frame.get("data")
            raw = data.get("messages") if isinstance(data, dict) else data
            # Project only the counters consumed by chatStore. Never send the
            # underlying checkpoint (it can include earlier private drafts).
            stats = [_usage_only(msg) for msg in raw] if isinstance(raw, list) else []
            return {**frame, "data": {"messages": stats}}
        tid = str(frame.get("thread_id") or "")
        key = (tid, str(frame.get("speaker_agent_id") or frame.get("agent_id") or ""))
        if kind in ("reasoning", "thinking"):
            if key in self._active:
                return None
            self._active.add(key)
            meta = {
                k: frame[k]
                for k in (
                    "thread_id",
                    "agent_id",
                    "speaker_agent_id",
                    "node",
                    "team_wrapup",
                    "stream_id",
                )
                if k in frame
            }
            return {**meta, "type": "reasoning", "content": "正在分析…"}
        if kind in ("error", "done", "hitl_required"):
            self._active = {item for item in self._active if item[0] != tid}
        elif kind in ("token", "tool_call_chunk", "tool_result"):
            self._active.discard(key)
        return frame


def _history_block(block: Any) -> Any:
    if not isinstance(block, dict):
        return block
    if block.get("type") in ("thinking", "reasoning"):
        return {"type": "thinking", "thinking": "已完成分析"}
    if block.get("type") == "text" and isinstance(block.get("text"), str):
        text = visible_prose(block["text"])
        if not text and block["text"].strip():
            return {"type": "thinking", "thinking": "已完成分析"}
        return {**block, "text": localize_comparisons(text)}
    return block


def customer_history(server: Any, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply after archive/projection selection and recovery. Keep tool records verbatim."""
    if not _client(server):
        return messages
    result = []
    for msg in messages:
        raw = msg.get("content")
        if msg.get("role") == "assistant":
            if isinstance(raw, list):
                msg = {**msg, "content": [_history_block(block) for block in raw]}
            elif isinstance(raw, str):
                msg = {**msg, "content": localize_comparisons(visible_prose(raw))}
        result.append(msg)
    return result
