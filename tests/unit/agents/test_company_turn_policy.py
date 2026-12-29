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
        ("简述账票差异，销售80万元，账面60万元，列出待核项目，避免直接定性。", "brief"),
        ("办公费4000元请简要列出借贷分录，核平即可。", "brief"),
        ("盘点120件，账面123件，一句话说明审计差异。", "brief"),
        ("采购合同总价20万元，简要拟一条替换条款。", "direct"),
        ("按20%和15%税率比选两方案，简要列出净得差异。", "direct"),
        ("请用一句话拟定5万元协议的付款条款。", "direct"),
        ("简单列出余额和借贷分录，金额300元。请深入分析，答复200字内。", "direct"),
        ("审议金额12万元，简述差异与责任认定。", "direct"),
        ("简述借贷分录，需适用最新法规。", "direct"),
        ("简述账票差异，是否应纳税200元？", "direct"),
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


@pytest.mark.parametrize(
    ("question", "legacy"),
    [
        ("请简要回答。", "quick"),
        ("请简要判断风险。", "direct"),
        ("列出借贷分录，金额300元，一句话。", "brief"),
    ],
)
def test_adviser_output_length_cannot_remove_tools_or_override_depth(question, legacy):
    model = ChatOpenAI(model=REF.split("/")[-1], api_key="dummy", extra_body={})
    request = ModelRequest(
        model=model,
        messages=[HumanMessage(question)],
        tools=[{"name": "write_todos"}, {"function": {"name": "task"}}, {"name": "read_file"}],
    )
    turn = {"configurable": {"model": REF}}
    policy.configure_turn(turn, REF, question)
    cfg = turn["configurable"]
    assert cfg["kxcz_turn_policy"] == legacy
    assert policy.TurnPolicyMiddleware(REF, adviser=True).prepare(request, cfg) is request
    assert policy.TurnPolicyMiddleware(REF).prepare(request, cfg).tools == [{"name": "read_file"}]


async def test_adviser_retains_explicit_no_delegation_for_one_turn_only(monkeypatch):
    turn = {"configurable": {"model": REF}}
    monkeypatch.setattr(policy, "get_config", lambda: turn)
    mw = policy.TurnPolicyMiddleware(REF, adviser=True)
    question = "仅由你独立判断，简要说明。"
    policy.configure_turn(turn, REF, question)
    req = ModelRequest(
        model=ChatOpenAI(model=REF.split("/")[-1], api_key="dummy"),
        messages=[HumanMessage(question)],
        tools=[{"name": "write_todos"}, {"name": "task"}],
    )
    internal = req.override(tools=[])
    assert mw.prepare(internal, turn["configurable"]) is internal
    assert mw.prepare(req, turn["configurable"]).tools == [{"name": "write_todos"}]
    task = SimpleNamespace(tool_call={"name": "task", "id": "t", "args": {}})

    async def allowed(_):
        return ToolMessage(content="ok", tool_call_id="t")

    assert (await mw.awrap_tool_call(task, allowed)).status == "error"
    policy.configure_turn(turn, REF, "简要说明。")
    assert (await mw.awrap_tool_call(task, allowed)).text == "ok"
    task.tool_call["args"] = {"subagent_type": policy.reader_spec()["name"]}
    assert (await mw.awrap_tool_call(task, allowed)).status == "error"
    policy.configure_turn(turn, REF, "并行核对两份文件")
    assert (await mw.awrap_tool_call(task, allowed)).text == "ok"


def test_short_evidence_budget_respects_provider_and_explicit_settings():
    text = "请简述租金12000元均摊的借贷分录。"
    chat = ChatOpenAI(model="qwen3.8-flash", api_key="dummy", extra_body={"preserved": True})
    mw = policy.TurnPolicyMiddleware(REF)
    req = ModelRequest(model=chat, messages=[HumanMessage(text)])
    turn = {"configurable": {"model": REF}}
    policy.configure_turn(turn, REF, text)
    cfg = turn["configurable"]
    after = mw.prepare(req, cfg)
    assert "口径和假设" in after.system_message.text
    assert "不擅加费用" in after.system_message.text
    assert after.model.extra_body == {
        "enable_thinking": True,
        "thinking_budget": 256,
        "preserved": True,
    }
    assert chat.extra_body == {"preserved": True}
    for alias in (
        "kxcz-company/qwen3.7-plus",
        "personal/qwen3.8-flash",
        "kxcz-company/qwen3.8-flash-custom",
    ):
        assert policy.turn_policy(alias, text) != "brief"
        assert mw.prepare(req, {**cfg, "model": alias}).model is chat
    for setting in (
        {"enable_thinking": False},
        {"enable_thinking": True},
        {"thinking_budget": 2048},
        {"reasoning_effort": "high"},
    ):
        assert mw.prepare(req, {**cfg, CONFIG_KEY: {"extra_body": setting}}).model is chat
        preset = chat.model_copy(update={"extra_body": setting})
        assert mw.prepare(req.override(model=preset), cfg).model is preset
    for preset in ({"model_kwargs": {"thinking_budget": 1024}}, {"reasoning_effort": "high"}):
        current = chat.model_copy(update=preset)
        assert mw.prepare(req.override(model=current), cfg).model is current
    assert mw.prepare(req.override(model_settings={"reasoning_effort": "high"}), cfg).model is chat
    policy.configure_turn(turn, REF, "详细复核合同合规性")
    assert mw.prepare(req, turn["configurable"]) is req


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
