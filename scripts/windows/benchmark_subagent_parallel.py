"""Measure local Deep Agents task scheduling with no model service or customer data."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median
from time import perf_counter
from typing import Any, Self

from deepagents import create_deep_agent
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableConfig
from langsmith import tracing_context

TASKS = ("sheet-a", "sheet-b", "sheet-c", "sheet-d")
DELAY_SECONDS = 0.25
REPEATS = 5


@dataclass
class Activity:
    active: int = 0
    peak: int = 0
    calls: int = 0

    async def read(self, sheet: str) -> str:
        self.calls += 1
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(DELAY_SECONDS)
            return f"read {sheet}"
        finally:
            self.active -= 1


class OfflineModel(BaseChatModel):
    """Parent emits four task calls in one turn. Each child reads one synthetic sheet."""

    worker: Activity | None = None

    @property
    def _llm_type(self) -> str:
        return "offline-parallel-probe"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> Self:
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        raise NotImplementedError("This probe exercises asynchronous scheduling only")

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        if self.worker is not None:
            reply = AIMessage(content=await self.worker.read(messages[-1].text))
        elif isinstance(messages[-1], ToolMessage):
            results = {m.tool_call_id: m.text for m in messages if isinstance(m, ToolMessage)}
            if results != {sheet: f"read {sheet}" for sheet in TASKS}:
                raise RuntimeError(f"Incomplete or misrouted task results: {results}")
            reply = AIMessage(content="complete")
        else:
            reply = AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": sheet,
                        "name": "task",
                        "args": {"description": sheet, "subagent_type": "reader"},
                    }
                    for sheet in TASKS
                ],
            )
        return ChatResult(generations=[ChatGeneration(message=reply)])


async def main() -> None:
    activity = Activity()
    graph = create_deep_agent(
        model=OfflineModel(),
        subagents=[
            {
                "name": "reader",
                "description": "Read one independent sheet.",
                "system_prompt": "Return the simulated read result.",
                "model": OfflineModel(worker=activity),
            }
        ],
    )
    for limit in (1, 2, None):
        config: RunnableConfig = {} if limit is None else {"max_concurrency": limit}
        timings = []
        peaks = []
        for iteration in range(REPEATS + 1):
            activity.calls = activity.peak = 0
            started = perf_counter()
            result = await graph.ainvoke({"messages": [HumanMessage("Read all sheets.")]}, config)
            elapsed = perf_counter() - started
            if result["messages"][-1].text != "complete" or activity.calls != len(TASKS):
                raise RuntimeError("Expected one complete read per sheet")
            if activity.active or (limit and activity.peak > limit):
                raise RuntimeError("Concurrency bound or task cleanup failed")
            if iteration:  # Exclude one warmup per configuration.
                timings.append(elapsed)
                peaks.append(activity.peak)
        print(
            f"limit={limit or 'default'} reads={len(TASKS)} repeats={REPEATS} "
            f"median_ms={median(timings) * 1000:.1f} peak={min(peaks)}..{max(peaks)}"
        )


if __name__ == "__main__":
    with tracing_context(enabled=False):
        asyncio.run(main())
