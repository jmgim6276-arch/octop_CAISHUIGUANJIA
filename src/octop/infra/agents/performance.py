"""Turn-local numeric timing. Prompts, results and exception messages are never retained."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

from langchain_core.callbacks import BaseCallbackHandler


class TurnPerformance(BaseCallbackHandler):
    """Measure real model/tool callbacks with a monotonic clock, one instance per turn."""

    run_inline = True
    MAX_SPANS = 512

    def __init__(self, *, clock: Callable[[], float] = time.perf_counter) -> None:
        self._clock = clock
        self._started = clock()
        self._trace_id = uuid4().hex
        self._models: dict[UUID, dict[str, Any]] = {}
        self._tools: dict[UUID, dict[str, Any]] = {}
        self._phases: list[dict[str, Any]] = []
        self._dropped = 0

    def elapsed_ms(self) -> float:
        return round(max(0.0, self._clock() - self._started) * 1000, 3)

    def phase(self, name: str, started_ms: float) -> None:
        self._phases.append(
            {"name": name, "start_ms": started_ms, "duration_ms": self.elapsed_ms() - started_ms}
        )

    def _start(self, spans: dict[UUID, dict[str, Any]], run_id: UUID, **fields: Any) -> None:
        if len(spans) >= self.MAX_SPANS:
            self._dropped += 1
            return
        spans.setdefault(
            run_id,
            {"run_id": str(run_id), "start_ms": self.elapsed_ms(), "status": "running", **fields},
        )

    def _end(
        self,
        spans: dict[UUID, dict[str, Any]],
        run_id: UUID,
        status: str,
        error: BaseException | None = None,
    ) -> None:
        span = spans.get(run_id)
        if span is None or span["status"] != "running":
            return
        span["duration_ms"] = round(self.elapsed_ms() - span["start_ms"], 3)
        span["status"] = status
        if error is not None:
            span["error_type"] = type(error).__name__

    def on_chat_model_start(
        self, serialized: dict[str, Any], messages: Any, *, run_id: UUID, **kwargs: Any
    ) -> None:
        params = kwargs.get("invocation_params") or {}
        model = params.get("model") or params.get("model_name") or ""
        self._start(
            self._models, run_id, model=str(model)[:160], first_chunk_ms=None, first_text_ms=None
        )

    def on_llm_new_token(
        self, token: str | list[str | dict[str, Any]], *, run_id: UUID, **kwargs: Any
    ) -> None:
        span = self._models.get(run_id)
        if span is None:
            return
        elapsed = round(self.elapsed_ms() - span["start_ms"], 3)
        if span["first_chunk_ms"] is None:
            span["first_chunk_ms"] = elapsed
        message = getattr(kwargs.get("chunk"), "message", None)
        content = getattr(message, "content", token)
        if isinstance(content, list):
            text = "".join(
                str(block.get("text") or "")
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            )
        else:
            text = content if isinstance(content, str) else ""
        if text.strip() and span["first_text_ms"] is None:
            span["first_text_ms"] = elapsed

    def on_llm_end(self, response: Any, *, run_id: UUID, **kwargs: Any) -> None:
        span = self._models.get(run_id)
        if span is not None:
            usages = [
                usage
                for group in getattr(response, "generations", ())
                for generation in group
                if isinstance(
                    usage := getattr(getattr(generation, "message", None), "usage_metadata", None),
                    dict,
                )
            ]
            # Provider token usage can be absent on streamed or interrupted calls.
            for key, group_key, field in (
                ("input_tokens", None, "input_tokens"),
                ("output_tokens", None, "output_tokens"),
                ("cached_input_tokens", "input_token_details", "cache_read"),
                ("reasoning_tokens", "output_token_details", "reasoning"),
            ):
                counts = []
                for usage in usages:
                    group = usage.get(group_key) if group_key else usage
                    if isinstance(group, dict) and isinstance(count := group.get(field), int):
                        counts.append(count)
                span[key] = sum(counts) if counts else None
        self._end(self._models, run_id, "completed")

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        self._end(self._models, run_id, "error", error)

    def on_tool_start(
        self, serialized: dict[str, Any] | None, input_str: str, *, run_id: UUID, **kwargs: Any
    ) -> None:
        self._start(self._tools, run_id, name=str((serialized or {}).get("name") or "tool")[:100])

    def on_tool_end(self, output: Any, *, run_id: UUID, **kwargs: Any) -> None:
        self._end(self._tools, run_id, "completed")

    def on_tool_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        self._end(self._tools, run_id, "error", error)

    def finish(self, *, status: str = "completed") -> dict[str, Any]:
        for spans in (self._models, self._tools):
            for run_id in spans:
                self._end(spans, run_id, "incomplete" if status == "completed" else status)
        return {
            "schema_version": 1,
            "trace_id": self._trace_id,
            "status": status,
            "total_ms": self.elapsed_ms(),
            "model_calls": len(self._models),
            "tool_calls": len(self._tools),
            "models": list(self._models.values()),
            "tools": list(self._tools.values()),
            "phases": list(self._phases),
            "dropped_spans": self._dropped,
        }
