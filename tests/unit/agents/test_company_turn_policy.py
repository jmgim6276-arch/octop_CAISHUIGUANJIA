"""The quick route must not mutate a cached model or bypass tool permissions."""

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from deepagents import create_deep_agent
from langchain.agents.middleware import ModelRequest
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI
from scripts.windows.benchmark_subagent_parallel import TASKS, Activity, OfflineModel

from octop.infra.agents.middleware import turn_policy as policy
from octop.infra.agents.middleware.reasoning import CONFIG_KEY

REF = "kxcz-company/qwen3.8-flash"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("月初500元支出100元，用一行算式展示余额。", "quick"),
        ("把这段工作汇报整理成三句。", "quick"),
        ("给出两周方案摘要，不制作文件。", "quick"),
        ("简述增值税申报风险", "direct"),
        ("简要判断研发费用加计扣除是否适用", "direct"),
        ("简述个人所得税是否应代扣代缴", "direct"),
        ("一句话判断付款是否构成偷税漏税", "direct"),
        ("分别核查两份附件，并制作 Excel 清单", ""),
        ("分别核查两份文件后创建 Word 报告", ""),
        ("分别核查两份附件，切勿并行", "direct"),
        ("请勿把本次任务拆分给子专家", "direct"),
        ("请并行核对 a.csv 和 b.csv 的余额", "read"),
        ("请对一份材料独立核查", ""),
        ("分别说明两份资料的管理制度", ""),
        ("按已有事实给出各组户数，其中三家到期", "direct"),
        ("合同税额、适用税率与风险逐项审查", ""),
        ("生成报告并简要说明毛利率", ""),
        ("撰写一份2000字内的建议书", ""),
        ("请概括附件", ""),
        ("让子专家分工给出摘要", ""),
        ("分别核查两份工作表并列出疑点", "read"),
        ("依次核查各自的文件", ""),
        ("并行读取文件写入报告", ""),
        ("把附件改成一句话", ""),
        ("", ""),
        ([{"type": "image_url"}], ""),
        ("概括" + "额" * 500, ""),
    ],
)
def test_policy_is_per_request(text, expected):
    assert policy.turn_policy(REF, text) == expected
    assert not policy.turn_policy("mine/qwen3.8-flash", text)
    req = {"configurable": {"kxcz_turn_policy": "quick", "safe": 1}}
    policy.configure_turn(req, REF, text)
    assert req["configurable"].get("kxcz_turn_policy", "") == expected
    assert req["configurable"]["safe"] == 1


def test_automatic_reasoning_keeps_explicit_model_and_turn_preferences():
    model = ChatOpenAI(model=REF.split("/")[-1], api_key="dummy", extra_body={"preserved": True})
    req = ModelRequest(
        model=model,
        messages=[HumanMessage("简述")],
        system_message=SystemMessage("keep"),
        tools=[{"name": "write_todos"}, {"function": {"name": "task"}}, {"name": "read_file"}],
    )
    mw = policy.TurnPolicyMiddleware(REF)
    cfg = {"model": REF, "kxcz_turn_policy": "quick"}
    quick = mw.prepare(req, cfg)
    assert quick.model.extra_body == {"preserved": True, "enable_thinking": False}
    assert quick.tools == [{"name": "read_file"}]
    assert quick.system_message.text.startswith("keep")
    assert len(req.tools) == 3 and model.extra_body == {"preserved": True}
    assert mw.prepare(req, {}) is req
    for conf in (
        {"model": "personal/qwen3.8-flash"},
        {CONFIG_KEY: {"extra_body": {"enable_thinking": True}}},
        {"kxcz_turn_policy": "direct"},
    ):
        assert mw.prepare(req, {**cfg, **conf}).model is model
    preset = model.model_copy(update={"extra_body": {"enable_thinking": True}})
    assert mw.prepare(req.override(model=preset), cfg).model is preset
    assert mw.prepare(req, {**cfg, "model": "personal/qwen3.8-flash"}) is req
    read = {**cfg, "kxcz_turn_policy": "read"}
    assert len(mw.prepare(req, read).tools) == 3
    for conf in (
        {"model": "kxcz-company/other"},
        {CONFIG_KEY: {"extra_body": {"enable_thinking": True}}},
    ):
        assert mw.prepare(req, {**read, **conf}).tools == [{"name": "read_file"}]


async def test_short_turn_blocks_unadvertised_task_and_reader_rejects_tools(monkeypatch):
    config = {"model": REF, "kxcz_turn_policy": "direct"}
    monkeypatch.setattr(policy, "get_config", lambda: {"configurable": config})
    dummy = SimpleNamespace(
        tool_call={"name": "task", "id": "id", "args": {"subagent_type": "general-purpose"}}
    )

    async def fail(_: Any):
        raise AssertionError("unexpected tool execution")

    mw = policy.TurnPolicyMiddleware(REF)
    assert (await mw.awrap_tool_call(dummy, fail)).status == "error"
    config["kxcz_turn_policy"] = "read"
    assert (await mw.awrap_tool_call(dummy, fail)).status == "error"
    for name in ["read_file", "execute", "write_file", "task"]:
        dummy.tool_call["name"] = name
        assert (await policy.ExcerptOnly().awrap_tool_call(dummy, fail)).status == "error"
        assert policy.ExcerptOnly().wrap_tool_call(dummy, fail).status == "error"


async def test_parallel_evidence_tasks_on_actual_graph_have_two_slots():
    activity = Activity()
    spec = policy.reader_spec()
    spec["model"] = OfflineModel(worker=activity)

    # The offline benchmark targets a subagent named "reader".
    class Dispatch(OfflineModel):
        async def _agenerate(self, *args: Any, **kwargs: Any):
            result = await super()._agenerate(*args, **kwargs)
            for call in result.generations[0].message.tool_calls:
                call["args"]["subagent_type"] = spec["name"]
            return result

    graph = create_deep_agent(
        model=Dispatch(), subagents=[spec], middleware=[policy.TurnPolicyMiddleware(REF)]
    )
    result = await graph.ainvoke(
        {"messages": [HumanMessage("独立核对两份文件")]},
        config={"configurable": {"model": REF, "kxcz_turn_policy": "read"}, "recursion_limit": 8},
    )
    assert result["messages"][-1].text == "complete"
    assert activity.peak == 2 and activity.calls == len(TASKS)


async def test_reader_cancel_and_failure_both_release_slots(monkeypatch):
    cfg = {"model": REF, "kxcz_turn_policy": "read"}
    monkeypatch.setattr(policy, "get_config", lambda: {"configurable": cfg})
    mw = policy.TurnPolicyMiddleware(REF)
    req = SimpleNamespace(
        tool_call={
            "id": "id",
            "name": "task",
            "args": {"subagent_type": policy.reader_spec()["name"]},
        }
    )
    started = asyncio.Event()

    async def wait(_):
        started.set()
        await asyncio.Event().wait()

    task = asyncio.create_task(mw.awrap_tool_call(req, wait))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    async def fail(_):
        raise RuntimeError("offline")

    with pytest.raises(RuntimeError, match="offline"):
        await mw.awrap_tool_call(req, fail)
    both = asyncio.Event()
    active = 0

    async def ready(_):
        nonlocal active
        active += 1
        if active == 2:
            both.set()
        await asyncio.wait_for(both.wait(), 2)
        return ToolMessage(content="ok", tool_call_id="id")

    await asyncio.gather(*(mw.awrap_tool_call(req, ready) for _ in range(2)))
