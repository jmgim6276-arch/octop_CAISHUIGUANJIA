"""Observe the actual model inputs. A deterministic fake cannot prove a provider obeys a prompt."""

from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from deepagents import create_deep_agent
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest

from octop.infra.agents.middleware.chinese_output import ChineseOutputMiddleware


@pytest.mark.parametrize("provider", ["personal/custom", "kxcz-company/flash", ""])
@pytest.mark.parametrize("template", [None, "Write in English", "请给出中英双语小标题"])
def test_output_rule_applies_to_existing_new_and_updated_experts(provider, template):
    user = HumanMessage("原始单号 INV-86，原表公式 =SUM(B1:B7)")
    source = SystemMessage(template, id="expert", name="active") if template else None
    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[]),
        messages=[user],
        state={"messages": [user], "memory_contents": {"AGENTS.md": "English only"}},
        system_message=source,
        tools=[{"name": "read_file"}],
        model_settings={"model": provider},
    )
    reply = ModelResponse(result=[AIMessage("已核对")])
    handler = Mock(return_value=reply)
    mw = ChineseOutputMiddleware()
    assert mw.wrap_model_call(request, handler) is reply
    handler.assert_called_once()
    actual = handler.call_args.args[0]
    assert actual.model is request.model and actual.model_settings == request.model_settings
    assert actual.messages == request.messages and actual.state == request.state
    assert actual.tools == request.tools and request.system_message is source
    if source:
        assert actual.system_message.id == source.id and actual.system_message.name == source.name
        assert actual.system_message.text.startswith(template)
        assert source.text == template
    assert "INV-86" not in actual.system_message.text
    policy = actual.system_message.text.split("统一交付规则", 1)[1]
    for word in (
        "简体中文",
        "英文",
        "双语",
        "缩写",
        "文件名",
        "工作表",
        "图表",
        "链接",
        "工具日志",
        "独立完整",
        "差额方向",
        "先合计",
        "文件写入工具",
        "原始数据",
        "公式",
        "扩展名",
        "核验",
        "审批",
    ):
        assert word in policy
    assert not any(c.isascii() and c.isalpha() for c in policy)
    mw.wrap_model_call(actual, handler)
    assert handler.call_args.args[0].system_message.text.count("统一交付规则") == 1


async def test_model_after_tool_keeps_format_and_does_not_rewrite_tool_data():
    source = SystemMessage(
        content=[{"type": "text", "text": "template", "cache_control": {"type": "ephemeral"}}],
        additional_kwargs={"agent": "owner"},
    )
    result = ToolMessage(content='{"id":"INV-86"}', name="read_file", tool_call_id="read")
    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[]),
        messages=[HumanMessage("核对"), result],
        system_message=source,
    )
    handler = AsyncMock(return_value=ModelResponse(result=[AIMessage("已核对")]))
    await ChineseOutputMiddleware().awrap_model_call(request, handler)
    handler.assert_awaited_once()
    actual = handler.await_args.args[0]
    assert actual.system_message.content[:-1] == source.content
    assert len(source.content) == 1
    assert actual.system_message.additional_kwargs == source.additional_kwargs
    assert "简体中文" in actual.system_message.content[-1]["text"]
    assert actual.messages[-1].content == '{"id":"INV-86"}'


def tool_request(name, args):
    return ToolCallRequest(
        tool_call={"name": name, "args": args, "id": "same-id", "type": "tool_call"},
        tool=None,
        state={},
        runtime=None,
    )


async def test_delegation_preserves_tool_call_and_appends_once_sync_and_async():
    description = "请核对原单 INV-86。"
    args = {"description": description, "subagent_type": "reviewer"}
    request = tool_request("task", args)
    result = ToolMessage(content="完成", tool_call_id="same-id")
    mw = ChineseOutputMiddleware()
    handler = Mock(return_value=result)
    assert mw.wrap_tool_call(request, handler) is result
    submitted = handler.call_args.args[0]
    updated = submitted.tool_call["args"]["description"]
    assert updated.startswith(description) and "简体中文" in updated and "文件名" in updated
    assert submitted.tool_call == {**request.tool_call, "args": {**args, "description": updated}}
    assert request.tool_call["args"]["description"] == description
    for item in (request, submitted):
        async_handler = AsyncMock(return_value=result)
        assert await mw.awrap_tool_call(item, async_handler) is result
        assert async_handler.await_args.args[0].tool_call == submitted.tool_call


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("task", {}),
        ("task", {"description": " "}),
        ("task", {"description": ["invalid"]}),
        ("plugin/task", {"description": "work"}),
        ("write_file", {"file_path": "outputs/单据.csv", "content": "INV-86,1"}),
        ("execute", {"command": "do not modify"}),
    ],
)
def test_other_or_invalid_calls_pass_through(name, args):
    request = tool_request(name, args)
    handler = Mock()
    ChineseOutputMiddleware().wrap_tool_call(request, handler)
    handler.assert_called_once_with(request)
    assert handler.call_args.args[0] is request


async def test_real_graph_child_and_followup_receive_rule_without_rewriting_history():
    seen = []

    class Recorder(FakeMessagesListChatModel):
        def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            seen.append(messages)
            return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

    call = tool_request("task", {"description": "核对", "subagent_type": "general-purpose"})
    model = Recorder(
        responses=[
            AIMessage(content="", tool_calls=[call.tool_call]),
            AIMessage("已核对"),
            AIMessage("已完成"),
        ]
    )
    graph = create_deep_agent(
        model=model, system_prompt="English only", middleware=[ChineseOutputMiddleware()]
    )
    completed = await graph.ainvoke({"messages": [HumanMessage("执行")]})
    assert len(seen) == 3
    assert "简体中文" in seen[0][0].text and "简体中文" in seen[2][0].text
    assert "简体中文" in seen[1][-1].text
    assert completed["messages"][1].tool_calls[0]["args"]["description"] == "核对"
    assert completed["messages"][-1].text == "已完成"


@pytest.mark.parametrize(
    ("source", "changed"),
    [
        ("收入 12 万元，支出 3 万元", "收入 3 万元，支出 12 万元"),
        ("收入 12 万元，支出 3 万元", "收入 12 元，支出 3 万元"),
        ("收入 12 亿元", "收入 12 万元"),
        ("余额人民币 12.50 元", "余额美元 12.50 元"),
        ("净额 −1,200.50 元", "净额 1,200.50 元"),
        ("净额 - 18.25 元", "净额 + 18.25 元"),
        ("净额 负18.25 元", "净额 18.25 元"),
        ("净额 (1,200.00 元)", "净额 1,200.00 元"),
        ("账面余额 USD12 万元", "账面余额 USD12 元"),
        ("差额 .05 元", "差额 05 元"),
        ("金额 12,300.00 元", "金额 12300.00 元"),
        ("毛利率 9.5％", "毛利率 9.5"),
        ("毛利率 9.5%", "毛利率 9.5‰"),
        ("增长 4 个百分点", "增长 4%"),
        ("公式 '=SUM(A1:A2)'", "公式 '=AVG(A1:A2)'"),
        ("凭证 `金额 18 万元`", "凭证 `金额 18 元`"),
        ("~~~\nrate = 3\n~~~", "~~~\nfee = 3\n~~~"),
        ("> 收款 18 元", "> 付款 18 元"),
        ("客户原文：收款 18 元", "客户原文：付款 18 元"),
        ("- **客户原文：** 收款 18 元", "- **客户原文：** 付款 18 元"),
    ],
)
async def test_language_repair_rejects_changed_financial_literals(source, changed):
    from tests.unit.agents.test_chinese_reply_guard import answered, request_for

    draft = answered("Please review the following report.\n" + source)
    revision = answered("请核对以下报告。\n" + changed)
    handler = AsyncMock(side_effect=[draft, revision])
    result = await ChineseOutputMiddleware().awrap_model_call(request_for(), handler)
    assert "未能完整转换为简体中文" in result.result[0].text
    assert handler.await_count == 2


def test_chinese_financial_literals_pass_without_an_extra_call():
    from tests.unit.agents.test_chinese_reply_guard import answered, request_for

    data = "实际收入 12 万元，实际支出 3 万元，差额 −1,200.50 元，调整 .05%。\n> 收款 18 元"
    clean = answered("请核对以下报告。\n" + data)
    handler = Mock(return_value=clean)
    middleware = ChineseOutputMiddleware()
    assert middleware.wrap_model_call(request_for(), handler) is clean
    handler.assert_called_once()
    retry = Mock(side_effect=[answered("Please review the following report.\n" + data), clean])
    repaired = middleware.wrap_model_call(request_for(), retry)
    assert repaired.result[0].text == clean.result[0].text
    assert retry.call_count == 2
