from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from deepagents.backends import FilesystemBackend
from deepagents.middleware.summarization import create_summarization_middleware
from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from octop.infra.agents.middleware.fiscal_context import PROOF, install_protection, work_budget


def recorded_file(version):
    return ToolMessage(
        content="工作表：明细，单元格：B7，舍入方式：四舍五入",
        tool_call_id=version,
        artifact={"kxcz_deliverables": [{"path": "outputs/台账.xlsx", "id": version}]},
    )


def noise():
    return AIMessage(content="解释与讨论 " * 3200)


def reading(call_id, body, *, path="/明细.csv", name="read_file", **kwargs):
    call = {"id": call_id, "name": name, "args": {"file_path": path}}
    return [
        AIMessage(content="", tool_calls=[call]),
        ToolMessage(content=body, name=name, tool_call_id=call_id, **kwargs),
    ]


@pytest.mark.asyncio
async def test_repeated_reads_fit_without_an_extra_summary(tmp_path):
    model = FakeListChatModel(responses=["摘要"], profile={"max_input_tokens": 4200})
    mw = create_summarization_middleware(
        model, FilesystemBackend(root_dir=tmp_path, virtual_mode=True)
    )
    install_protection(mw)
    mw._acreate_summary = AsyncMock(wraps=mw._acreate_summary)
    body = "甲公司,三月,明细,B7,1,100.0000,13%\n" * 175
    messages = [
        HumanMessage(content="请核对明细"),
        AIMessage(content="请提供期间"),
        HumanMessage(content="期间：三月，金额更正为98.7650"),
        *reading("source", body),
        *reading("again", body),
        *reading("last", body),
        *reading("verify", body),
    ]
    req = ModelRequest(model=model, messages=messages, state={"messages": messages}, tools=[])
    handler = AsyncMock(return_value=ModelResponse(result=[AIMessage(content="完成")]))
    before = mw._count_tokens(messages, req.system_message, req.tools)
    assert mw._should_summarize(messages, before)
    await mw.awrap_model_call(req, handler)
    mw._acreate_summary.assert_not_awaited()
    handler.assert_awaited_once()
    sent = handler.await_args.args[0].messages
    after = mw._count_tokens(sent, req.system_message, req.tools)
    assert after < before * 0.35
    assert sent[:5] == messages[:5]
    assert all("source" in m.content for m in sent[6::2])
    assert [m.tool_call_id for m in sent[4::2]] == ["source", "again", "last", "verify"]
    assert all(m.content == body for m in req.state["messages"][4::2])


def test_repeated_reads_keep_changed_evidence_and_non_reads(tmp_path):
    model = FakeListChatModel(responses=["摘要"], profile={"max_input_tokens": 100000})
    mw = create_summarization_middleware(
        model, FilesystemBackend(root_dir=tmp_path, virtual_mode=True)
    )
    install_protection(mw)
    body = "甲公司,三月,明细,B7,1100.0000,13%\n" * 175
    messages = [
        HumanMessage(content="第一轮"),
        *reading("previous", body),
        HumanMessage(content="复核期间"),
        *reading("first", body),
        *reading("other-file", body, path="/副本.csv"),
        *reading("error", body, status="error"),
        *reading("changed", body.replace("1100", "1101", 1)),
        *reading("write", body, name="write_file"),
        *reading("write-again", body, name="write_file"),
        *reading("version", body, artifact={"kxcz_deliverables": [{"path": "a.csv"}]}),
        *reading("blocks", [{"type": "text", "text": body}]),
        *reading("new", body),
        *reading("repeat", body),
    ]
    req = ModelRequest(model=model, messages=messages, state={"messages": messages}, tools=[])
    sent = []

    def downstream(request):
        sent.extend(request.messages)
        return ModelResponse(result=[AIMessage(content="完成")])

    mw.wrap_model_call(req, downstream)
    assert sent[:-1] == messages[:-1]
    assert "new" in sent[-1].content and sent[-1].content != body
    assert messages[-1].content == body


def test_summary_between_reads_keeps_the_source_resolvable(tmp_path):
    model = FakeListChatModel(responses=["摘要"], profile={"max_input_tokens": 4200})
    mw = create_summarization_middleware(
        model, FilesystemBackend(root_dir=tmp_path, virtual_mode=True)
    )
    # Force the real summary boundary immediately after the first result.
    mw._determine_cutoff_index = lambda _: 4
    install_protection(mw)
    body = "甲公司,三月,明细,B7,1100.0000,13%\n" * 175
    messages = [
        HumanMessage(content="请核对明细"),
        noise(),
        *reading("original-read", body),
        *reading("second-read", body),
    ]
    req = ModelRequest(model=model, messages=messages, state={"messages": messages}, tools=[])
    current = mw._get_effective_messages(req)
    assert "original-read" in current[-1].content
    assert mw._determine_cutoff_index(current) == 0

    # A new instruction makes those same reads eligible for archival.
    history = [*messages, HumanMessage(content="复核三月结果")]
    follow_up = req.override(messages=history, state={"messages": history})
    assert mw._get_effective_messages(follow_up) == history
    sent = []

    def downstream(request):
        sent.extend(request.messages)
        return ModelResponse(result=[AIMessage(content="完成")])

    result = mw.wrap_model_call(follow_up, downstream)
    event = result.command.update["_summarization_event"]
    assert event["cutoff_index"] == 4
    records = sent[0].additional_kwargs[PROOF]
    assert any(r.get("call") == "original-read" and r["result"] == body for r in records)
    assert "original-read" in sent[0].text and "1100.0000" in sent[0].text
    assert sent[-2].tool_call_id == "second-read" and "original-read" in sent[-2].content
    assert sent[-1] == history[-1]
    assert history[-2].content == body


@pytest.mark.asyncio
async def test_chained_real_summary_events(tmp_path):
    model = FakeListChatModel(responses=["待办"], profile={"max_input_tokens": 4200})
    mw = create_summarization_middleware(
        model, FilesystemBackend(root_dir=tmp_path, virtual_mode=True)
    )
    install_protection(mw)
    source = "客户主体：甲公司，期间：三月，币种：人民币，单位：元，含税口径：含税，金额：1,100.0000，税率：13%"
    messages = [
        HumanMessage(content=source),
        recorded_file("v1"),
        noise(),
        HumanMessage(content="金额更正为98.7650"),
        recorded_file("v2"),
    ]
    state = {}
    seen = []

    async def downstream(req):
        seen.append(req.messages)
        return ModelResponse(result=[AIMessage(content="收到")])

    for instruction in ["继续按更正数核对", "现在复核终版", "汇总"]:
        messages.extend(
            [
                noise(),
                HumanMessage(content=instruction),
                AIMessage(content="", tool_calls=[{"id": "latest", "name": "verify", "args": {}}]),
                ToolMessage(content="最新返回", tool_call_id="latest"),
            ]
        )
        req = ModelRequest(
            model=model, messages=messages, state=dict(state, messages=messages), tools=[]
        )
        result = await mw.awrap_model_call(req, downstream)
        state.update(result.command.update)
        assert seen[-1][-3:] == messages[-3:]
        records = state["_summarization_event"]["summary_message"].additional_kwargs[PROOF]
        assert source in [r.get("instruction") for r in records]
        updates = [r for r in records if r.get("latest_customer_correction")]
        assert len(updates) == 1
        assert (
            Decimal(updates[0]["fields"][0]["literal"]).as_tuple() == Decimal("98.7650").as_tuple()
        )
        amounts = [
            field for r in records for field in r.get("fields", []) if field["field"] == "金额"
        ]
        assert [(f["literal"], f["current"]) for f in amounts] == [
            ("1,100.0000", False),
            ("98.7650", True),
        ]
        effective = next(f for f in amounts if f["current"])
        assert effective["scope"] == {"主体": "甲公司", "期间": "三月"}
        assert Decimal(effective["literal"]) * 2 == Decimal("197.5300")
        versions = [item for r in records for item in r.get("file_versions", [])]
        assert [(item["id"], item["current"]) for item in versions] == [("v1", False), ("v2", True)]
        assert any("B7" in str(r.get("result")) for r in records)
    assert list(tmp_path.rglob("*.md"))


@pytest.mark.asyncio
async def test_failed_archive_preserves_input(tmp_path):
    model = FakeListChatModel(responses=["概要"], profile={"max_input_tokens": 4200})
    mw = create_summarization_middleware(
        model, FilesystemBackend(root_dir=tmp_path, virtual_mode=True)
    )
    install_protection(mw)
    mw._aoffload_to_backend = AsyncMock(return_value=None)
    messages = [HumanMessage(content="金额：100.005"), noise(), HumanMessage(content="复核")]
    req = ModelRequest(model=model, messages=messages, tools=[], state={"messages": messages})
    handler = AsyncMock()
    with pytest.warns(UserWarning), pytest.raises(RuntimeError, match="原始记录保存失败"):
        await mw.awrap_model_call(req, handler)
    handler.assert_not_awaited()
    assert req.state == {"messages": messages}


def test_window_switch_and_cost_tiers():
    assert work_budget("qwen3.7-plus", "算税") == 256000
    assert work_budget("qwen3.7-plus", "跨期对账") == 512000
    assert work_budget("qwen3.7-plus", "全文逐条比对") == 983616
    assert work_budget("kimi-k2.5", "全文逐条比对") == 229376
    assert work_budget("qwen3-max", "长报告") == 245760
    assert work_budget("qwen3.7-plus-preview", "算税") is None


def test_switch_recomputes_real_trigger(monkeypatch, tmp_path):
    from octop.infra.agents.middleware import fiscal_context

    model = FakeListChatModel(responses=["摘要"], profile={"max_input_tokens": 991808})
    mw = create_summarization_middleware(
        model, FilesystemBackend(root_dir=tmp_path, virtual_mode=True)
    )
    install_protection(mw)
    cfg = {"configurable": {"kxcz_work_budget": work_budget("qwen3.8-max", "跨期对账")}}
    monkeypatch.setattr(fiscal_context, "get_config", lambda: cfg)
    assert not mw._should_summarize([], 200000)
    cfg["configurable"]["kxcz_work_budget"] = work_budget("kimi-k2.5", "跨期对账")
    assert mw._should_summarize([], 200000)
    repeated = ToolMessage(content="重复日志" * 400, tool_call_id="one")
    tail = HumanMessage(content="复核")
    original = [repeated, repeated.model_copy(update={"tool_call_id": "two"}), tail]
    assert not mw._truncate_args(original, 160000)[1]
    trimmed, changed = mw._truncate_args(original, 170000)
    assert changed and trimmed[0] is repeated and trimmed[-1] is tail
    assert original[1].content == repeated.content


def test_104_accepts_extended_catalog_envelope():
    from octop.infra.agents.providers.bailian_limits import catalog_limits
    from octop.infra.company_accounts.models import CompanyCatalog

    catalog = {
        "version": "test",
        "default_model": "qwen3-max",
        "models": [{"id": "qwen3-max", "name": "Max"}],
    }
    response = {"catalog": catalog, "model_limits": catalog_limits(["qwen3-max"])}
    assert CompanyCatalog.model_validate(response["catalog"]).default_model == "qwen3-max"
    assert response["model_limits"]["qwen3-max"] == {
        "context_window": 262144,
        "max_input_tokens": 258048,
        "max_output_tokens": 65536,
    }
