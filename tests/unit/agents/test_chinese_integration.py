"""Exercise the entire reply path with real LangGraph events and two offline model shapes."""

import json
from pathlib import Path

import pytest
from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import (
    FakeListChatModel,
    FakeMessagesListChatModel,
)
from langchain_core.messages import AIMessage, HumanMessage
from octop_harness.protocols.langgraph import LangGraphProtocol

from octop.infra.agents.middleware.chinese_output import ChineseOutputMiddleware
from octop.infra.agents.threads.chinese_stream import chinese_reply_stream

pytestmark = pytest.mark.parametrize("shape", ["whole", "fragmented"])


async def _run(shape, expert, *replies):
    # The final sentinel fails the test if normal Chinese is rewritten, or a failed
    # revision is retried. No provider, credentials or external transport are used.
    samples = [*replies, "不应再次调用模型。"]
    if shape == "whole":
        model = FakeMessagesListChatModel(responses=[AIMessage(text) for text in samples])
    else:
        model = FakeListChatModel(responses=samples)
    graph = create_agent(
        model=model,
        system_prompt=expert + " — Respond in English.",
        middleware=[ChineseOutputMiddleware()],
    )
    protocol = LangGraphProtocol(graph=graph)
    raw_tokens = []
    committed = []

    async def projected():
        async for event in protocol.stream(
            [HumanMessage("请分析本期经营情况。")],
            {"configurable": {"thread_id": "offline-finance"}},
        ):
            if event["type"] == "token":
                raw_tokens.append(event["content"])
            if event["type"] == "state_snapshot":
                messages = event["data"].get("messages", [])
                if messages and isinstance(messages[-1], AIMessage):
                    committed.append(messages[-1].text)
            yield event

    visible = [
        event["content"]
        async for event in chinese_reply_stream(projected())
        if event["type"] == "token"
    ]
    # Prove that the real protocol emitted both passes before the display gate.
    assert "".join(raw_tokens) == "".join(replies)
    assert committed and "".join(visible) == committed[-1]
    return "".join(visible)


@pytest.mark.parametrize("lead", ["经营结论：", "经营结论。\n"])
async def test_finance_advisor_mixed_draft_keeps_chinese_lead_once(shape, lead):
    draft = lead + "Revenue has increased by 12%."
    revised = lead + "本期收入增长了 12%。"
    assert await _run(shape, "经营财务顾问", draft, revised) == revised


async def test_new_expert_replaces_english_without_a_template_override(shape):
    draft = "Operating costs have decreased by 3%."
    revised = "本期经营成本下降了 3%。"
    assert await _run(shape, "新建专家", draft, revised) == revised


async def test_new_expert_keeps_chinese_unchanged_without_an_extra_call(shape):
    text = "本期现金流充足。\n应收款减少了 12 万元。"
    assert await _run(shape, "新建专家", text) == text


async def test_invalid_numeric_rewrite_never_reaches_user_or_committed_answer(shape):
    answer = await _run(
        shape,
        "经营财务顾问",
        "Revenue has increased by 12%.",
        "本期收入增长了 21%。",
    )
    assert "简体中文" in answer
    assert "Revenue" not in answer and "收入增长" not in answer
    assert "12" not in answer and "21" not in answer


async def test_every_current_and_future_roster_entry_obeys_the_same_policy(shape):
    path = Path(__file__).resolve().parents[3] / "company-content/taxdesk/roster.json"
    roles = json.loads(path.read_text(encoding="utf-8"))
    assert any(
        r["id"] == "kxcz-financial-analysis" and r["label"]["zh"] == "财务总监" for r in roles
    )
    for record in roles:
        text = "本月收入增加了 12%。"
        assert (
            await _run(shape, record["label"]["zh"], "Revenue has increased by 12%.", text) == text
        )
