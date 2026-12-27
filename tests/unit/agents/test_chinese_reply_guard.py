from unittest.mock import AsyncMock, Mock

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from octop.infra.agents.middleware.chinese_output import ChineseOutputMiddleware


def request_for(expert="经营财务顾问"):
    return ModelRequest(
        model=FakeMessagesListChatModel(responses=[]),
        system_message=SystemMessage(expert + " — Write in English."),
        messages=[HumanMessage("分析本期财务状况")],
        tools=[{"name": "write_file"}],
        tool_choice="required",
    )


def answered(text, **kw):
    return ModelResponse(result=[AIMessage(content=text, **kw)])


@pytest.mark.parametrize("expert", ["经营财务顾问", "财务总监", "新建顾问", "更新后团队"])
async def test_only_the_answer_is_rewritten_and_no_business_tool_can_run(expert):
    req = request_for(expert)
    bad = answered(
        "## Cash flow analysis\nRevenue increased by 12%.",
        usage_metadata={"input_tokens": 8, "output_tokens": 6, "total_tokens": 14},
    )
    good = answered(
        "## 现金流分析\n收入增长了 12%。",
        usage_metadata={"input_tokens": 11, "output_tokens": 7, "total_tokens": 18},
    )
    mw = ChineseOutputMiddleware()
    for asynchronous in (False, True):
        handler = (AsyncMock if asynchronous else Mock)(side_effect=[bad, good])
        out = (
            await mw.awrap_model_call(req, handler)
            if asynchronous
            else mw.wrap_model_call(req, handler)
        )
        assert out.result[0].text == good.result[0].text
        assert out.result[0].usage_metadata["total_tokens"] == 32
        assert handler.call_count == 2
        repair = handler.call_args.args[0]
        assert repair.tools == [] and repair.tool_choice is None
        assert len(repair.messages) == 1 and "Cash flow" in repair.messages[0].text
        assert "分析本期财务状况" not in repair.messages[0].text
        assert req.tools and "Cash flow" in bad.result[0].text


@pytest.mark.parametrize(
    "fail",
    [
        answered("Revenue increased by 12%."),
        answered("收入增加 120%。"),
        answered("增长了 12%。", tool_calls=[{"name": "send_mail", "args": {}, "id": "bad"}]),
        RuntimeError("unavailable"),
    ],
)
def test_failed_language_repair_neither_leaks_nor_replays(fail):
    handler = Mock(side_effect=[answered("Revenue increased by 12%."), fail])
    result = ChineseOutputMiddleware().wrap_model_call(request_for(), handler)
    assert handler.call_count == 2 and "简体中文" in result.result[0].text
    assert not result.result[0].tool_calls


def test_tools_and_machine_data_are_not_translated():
    calls = [{"name": "execute", "args": {"command": "run --summary"}, "id": "task1"}]
    reply = answered("I will prepare the report now.", tool_calls=calls)
    handler = Mock(return_value=reply)
    result = ChineseOutputMiddleware().wrap_model_call(request_for(), handler)
    assert result.result[0].tool_calls == reply.result[0].tool_calls
    assert result.result[0].text == "正在处理。"
    handler.assert_called_once()
    for text in (
        "客户 ACME Ltd.，单号 INV-86，金额 1,234 元。",
        "公式为 `=SUM(A1:A5)`。",
        "请查看[对账单](https://example.org/annual/report)。",
    ):
        ok = answered(text)
        handler = Mock(return_value=ok)
        assert ChineseOutputMiddleware().wrap_model_call(request_for(), handler) is ok
        handler.assert_called_once()


async def test_real_graph_ignores_english_instructions_and_checkpoints_chinese():
    from deepagents import create_deep_agent

    class Recorder(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    graph = create_deep_agent(
        model=Recorder(
            responses=[
                AIMessage("The operating expenses increased by 10%."),
                AIMessage("经营费用增加了 10%。"),
            ]
        ),
        system_prompt="Write in English",
        middleware=[ChineseOutputMiddleware()],
    )
    result = await graph.ainvoke({"messages": [HumanMessage("经营分析")]})
    assert result["messages"][-1].text == "经营费用增加了 10%。"
    assert all("operating expenses" not in message.text for message in result["messages"])


@pytest.mark.parametrize(
    ("source", "revised"),
    [
        ("Please verify INV-86.", "请核对发票号INV-68。"),
        ("Please verify INV86.", "请核对发票号PO86。"),
        ("Please verify =SUM(A1:A5).", "请核对=AVG(A1:A5)。"),
        ("Please review [report](https://example.com/a)", "请查看[报告](https://example.com/b)"),
    ],
)
def test_do_not_change_business_identifiers_formulas_or_links(source, revised):
    handler = Mock(side_effect=[answered(source), answered(revised)])
    result = ChineseOutputMiddleware().wrap_model_call(request_for(), handler)
    assert "简体中文" in result.result[0].text


def test_keep_identifier_adjacent_to_chinese():
    handler = Mock(
        side_effect=[answered("Please verify INV-86."), answered("请核对发票号INV-86。")]
    )
    result = ChineseOutputMiddleware().wrap_model_call(request_for(), handler)
    assert result.result[0].text == "请核对发票号INV-86。"


@pytest.mark.parametrize(
    "draft",
    [
        "The user is asking me to analyze this month.\nLet me look in the outbound directory.",
        "<thinking>Check the workspace.</thinking>",
        "<analysis>Review the raw memory</analysis>",
        "Let me check the financial files.",
    ],
)
def test_private_plan_is_not_translated_or_repeated_to_customer(draft):
    answer = "本月收入与支出还需补充明细。"
    mw = ChineseOutputMiddleware()
    handler = Mock(return_value=answered(draft + "\n\n" + answer))
    out = mw.wrap_model_call(request_for(), handler)
    assert out.result[0].text == answer and handler.call_count == 1
    tool = {"name": "ls", "args": {"path": "reports"}, "id": "call1"}
    handler = Mock(return_value=answered(draft, tool_calls=[tool]))
    result = mw.wrap_model_call(request_for(), handler).result[0]
    assert result.text == "正在处理。" and result.tool_calls[0]["args"] == tool["args"]
    assert handler.call_count == 1
