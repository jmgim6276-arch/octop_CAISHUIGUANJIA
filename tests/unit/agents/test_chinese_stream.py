"""Verify language at the user-visible stream boundary, independently of the model."""

from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from octop_harness.protocols.langgraph import LangGraphProtocol
from tests.unit.agents.test_agent_manager import manager  # noqa: F401

from octop.infra.agents.threads.chinese_stream import chinese_reply_stream


def token(text):
    return {"type": "token", "node": "model", "content": text}


async def events(*items):
    for item in items:
        yield item


def visible(items):
    return "".join(item["content"] for item in items if item["type"] == "token")


@pytest.mark.parametrize("resume", [False, True])
async def test_finance_expert_holds_both_model_calls_until_the_final_update(manager, resume):  # noqa: F811
    prefix = "经营分析如下。\n"
    revised = prefix + "本月毛利率有所上升。"
    usage = {"type": "usage", "usage": {"total_tokens": 15}}
    approval = {"type": "hitl_required", "request": {"actions": ["save"]}}
    call = {"type": "tool_call_chunk", "name": "task", "id": "t1", "args": '{"query":"profit"}'}
    result = {"type": "tool_result", "messages": [{"role": "tool", "content": "Profit"}]}
    committed = {
        "type": "state_update",
        "node": "model",
        "data": {"messages": [AIMessage(revised)]},
    }
    snapshot = {
        "type": "state_snapshot",
        "data": {"messages": [HumanMessage("hello"), AIMessage(revised)]},
    }
    raw = [
        call,
        result,
        token(prefix),
        token("G"),
        token("ross profit has increased."),
        usage,
        token(prefix),
        token("本月毛利率有所上升。"),
        usage,
        committed,
        snapshot,
        approval,
    ]

    async def generate(*_args, **_kwargs):
        async for chunk in events(*raw):
            yield chunk

    manager._harness_manager = SimpleNamespace(stream=generate, resume_hitl=generate)
    stream = (
        manager.resume_hitl("FINANCE", "thr-1", [{"type": "approve"}])
        if resume
        else manager.stream("FINANCE", {"thread_id": "thr-1"})
    )
    items = [item async for item in stream]
    assert visible(items) == revised
    assert [item for item in items if item["type"] != "token"] == [
        call,
        result,
        usage,
        usage,
        committed,
        snapshot,
        approval,
    ]
    assert items[0] is call and items[1] is result and items[-1] is approval


async def test_chinese_reaches_consumer_before_graph_returns():
    released = False
    first = token("本月收入")

    async def produce():
        yield first
        assert released
        yield token("增长了 20%。")

    stream = chinese_reply_stream(produce())
    assert await anext(stream) is first
    released = True
    assert visible([event async for event in stream]) == "增长了 20%。"


@pytest.mark.parametrize("prefix", ["", "财务结论", "财务结论：", "财务结论：\n"])
async def test_graph_projection_only_forwards_verified_rewrite_once(prefix):
    final = "财务结论：\n收款有所改善。"

    class Graph:
        async def astream(self, _request, **kwargs):
            yield {
                "type": "values",
                "data": {
                    "messages": [AIMessage("previous answer"), HumanMessage("本月回款如何？")]
                },
            }
            for text in [prefix, "Th", "e cash balance has improved.", final]:
                yield {
                    "type": "messages",
                    "data": (AIMessageChunk(content=text), {"langgraph_node": "model"}),
                }
            yield {
                "type": "updates",
                "data": {
                    "model": {
                        "messages": [
                            AIMessage(
                                content=[
                                    {"type": "text", "text": "财务结论：\n"},
                                    {"type": "text", "text": "收款有所改善。"},
                                ]
                            )
                        ]
                    }
                },
            }

    protocol = LangGraphProtocol(graph=Graph())
    projected = protocol.stream([HumanMessage("请核对")], {})
    items = [event async for event in chinese_reply_stream(projected)]
    assert visible(items) == final


async def test_capacity_followup_waits_for_model_commit_across_parallel_and_later_reads():
    read = ToolMessage("资料", name="read_file", tool_call_id="read")
    receipt = ToolMessage("已核算", name="check_order_capacity", tool_call_id="calc")
    call = {"name": "read_file", "id": "again", "args": {}}
    final = "复核时间最多再排两单。"
    draft = "还能排三单。"

    class Graph:
        async def astream(self, _request, **kwargs):
            yield {"type": "updates", "data": {"tools": {"messages": [read]}}}
            yield {"type": "updates", "data": {"tools": {"messages": [receipt, read]}}}
            meta = {"langgraph_node": "model"}
            yield {
                "type": "messages",
                "data": (AIMessageChunk(draft, tool_calls=[call]), meta),
            }
            yield {
                "type": "updates",
                "data": {"model": {"messages": [AIMessage(draft, tool_calls=[call])]}},
            }
            yield {
                "type": "updates",
                "data": {
                    "tools": {"messages": [read.model_copy(update={"tool_call_id": "again"})]}
                },
            }
            usage = {"input_tokens": 7, "output_tokens": 3, "total_tokens": 10}
            for text in (draft, final):
                yield {
                    "type": "messages",
                    "data": (AIMessageChunk(text, usage_metadata=usage), meta),
                }
            yield {"type": "values", "data": {"messages": [AIMessage(draft)]}}
            yield {"type": "updates", "data": {"model": {"messages": [AIMessage(final)]}}}
            yield {"type": "values", "data": {"messages": [AIMessage(final)]}}

    protocol = LangGraphProtocol(graph=Graph())
    messages = [HumanMessage("换了复核工时呢？")]
    stream = protocol.stream(messages, {})
    items = [item async for item in chinese_reply_stream(stream, messages=messages)]
    assert [item["type"] for item in items] == [
        "tool_result",
        "tool_result",
        "tool_call_chunk",
        "state_update",
        "tool_result",
        "usage",
        "usage",
        "state_snapshot",
        "token",
        "state_update",
        "state_snapshot",
    ]
    assert visible(items) == final


@pytest.mark.parametrize("end", [None, "done", "error", "hitl_required"])
async def test_capacity_draft_never_becomes_the_answer_without_a_commit(end):
    receipt = ToolMessage("已核算", name="check_order_capacity", tool_call_id="calc")
    result = {"type": "tool_result", "messages": [receipt]}
    tail = [{"type": end}] if end else []
    raw = events(result, token("牺牲收入两千四。"), *tail)
    assert [item async for item in chinese_reply_stream(raw)] == [result, *tail]


async def test_capacity_commit_without_token_deltas_is_published_once():
    receipt = {"role": "tool", "name": "check_order_capacity", "status": "success"}
    result = {"type": "tool_result", "messages": [receipt]}
    update = {"type": "state_update", "data": {"messages": [AIMessage("待核经办工时。")]}}
    raw = events(result, update, update, {"type": "done"})
    assert visible([item async for item in chinese_reply_stream(raw)]) == "待核经办工时。"


async def test_replayed_and_failed_capacity_results_do_not_delay_normal_replies():
    old = ToolMessage("已核算", name="check_order_capacity", tool_call_id="old")
    failed = old.model_copy(update={"status": "error", "tool_call_id": "new"})
    result = {"type": "tool_result", "messages": [old, HumanMessage("新问题"), failed]}
    now = token("请补充工时。")
    stream = chinese_reply_stream(events(result, now))
    assert await anext(stream) is result
    assert await anext(stream) is now


@pytest.mark.parametrize("kind", ["state_update", "state_snapshot"])
async def test_hidden_rewrite_can_arrive_only_in_final_state(kind):
    state = {
        "type": kind,
        "data": {
            "messages": [
                {"role": "assistant", "content": "之前的回复"},
                {"role": "user", "content": "Summarize"},
                {"role": "assistant", "content": [{"type": "text", "text": "应收款下降。"}]},
            ]
        },
    }
    items = [
        event
        async for event in chinese_reply_stream(
            events(token("Please "), token("check the report."), state)
        )
    ]
    assert visible(items) == "应收款下降。"
    assert items[-1] is state


@pytest.mark.parametrize("end", [None, "error", "hitl_required", "done"])
async def test_uncertain_interrupted_foreign_drafts_are_not_released(end):
    raw = [token("利润分析。"), token("Operating "), token("income increased during the period.")]
    if end:
        raw.append({"type": end})
    items = [event async for event in chinese_reply_stream(events(*raw))]
    assert "Operating" not in visible(items) and "income" not in visible(items)
    assert visible(items).startswith("利润分析。")
    if end:
        assert items[-1] is raw[-1]


async def test_preserve_literal_urls_and_original_numbers_across_fragments():
    text = (
        "核对 [原始数据](https://example.invalid/a_b) 中的编号 "
        + chr(96)
        + "INV-031"
        + chr(96)
        + "，金额 1,098.30 元。"
    )
    items = [
        event
        async for event in chinese_reply_stream(
            events(
                *(token(char) for char in text),
                {"type": "state_update", "data": {"messages": [AIMessage(text)]}},
            )
        )
    ]
    assert visible(items) == text


async def test_cut_word_does_not_leak_before_an_interruption_or_end_of_stream():
    card = {"type": "hitl_required", "request": {"action_requests": [{"name": "save"}]}}
    raw = [token("以下为分析。"), token("Operat"), card]
    items = [event async for event in chinese_reply_stream(events(*raw))]
    assert items == [raw[0], card]
    items = [event async for event in chinese_reply_stream(events(token("Operat")))]
    assert "Operat" not in visible(items) and "中文" in visible(items)


async def test_inline_thought_split_between_deltas_never_reaches_visible_prose():
    raw = "<think>Let me check the workspace.</think>本月毛利为 4 万元。"
    state = {"type": "state_update", "data": {"messages": [AIMessage(raw)]}}
    items = [item async for item in chinese_reply_stream(events(*(token(c) for c in raw), state))]
    assert visible(items) == "本月毛利为 4 万元。"
    assert items[-1] is state


async def test_midstream_error_is_not_converted_to_an_extra_model_response():
    async def failed():
        yield token("请核对。")
        yield token("This English draft is incomplete")
        raise RuntimeError("interrupted")

    stream = chinese_reply_stream(failed())
    assert await anext(stream) == token("请核对。")
    with pytest.raises(RuntimeError, match="interrupted"):
        await anext(stream)
