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


async def test_dashboard_copy_uses_the_checked_model_update_after_guide_reads():
    from octop.infra.agents.threads.answer_lead import business_reply_text
    from octop.infra.gateway.process.harness_request import build_harness_request

    question = "首次拜访网店老板，第一问谈利润，拿什么材料回答？"
    req = build_harness_request(thread_id="shop", user_id=1, source="dashboard", text=question)
    assert req["messages"] == [{"role": "user", "content": question}]
    draft = "| 问题 | 依据 |\n|---|---|\n| 赚了多少？ | 订单与结算单 |"
    read = ToolMessage("已读", name="read_file", tool_call_id="guide")
    checked = business_reply_text([HumanMessage(question), read], AIMessage(draft))
    assert "出库成本" in checked and checked != draft
    card = {
        "id": "a" * 64,
        "name": "拜访.docx",
        "path": "generated/拜访.docx",
        "kind": "created",
        "producer": "manuscript",
    }
    reply = AIMessage(checked, additional_kwargs={"kxcz_deliverables": [card]})
    call = {"name": "read_file", "id": "guide", "args": {}}
    usage = {"type": "usage", "usage": {"total_tokens": 27}}
    result = {"type": "tool_result", "messages": [read]}
    stream = events(
        token("先发出的草稿"),
        {"type": "tool_call_chunk", **call},
        {"type": "state_update", "data": {"messages": [AIMessage("待查", tool_calls=[call])]}},
        result,
        token(draft[:14]),
        token(draft[14:]),
        usage,
        {"type": "state_snapshot", "data": {"messages": [AIMessage(draft)]}},
        {"type": "state_update", "node": "model", "data": {"messages": [reply]}},
        {"type": "state_snapshot", "data": {"messages": [reply]}},
        {"type": "done"},
    )
    items = [item async for item in chinese_reply_stream(stream, messages=req["messages"])]
    assert visible(items) == reply.text
    assert [item["type"] for item in items] == [
        "tool_call_chunk",
        "state_update",
        "tool_result",
        "usage",
        "state_snapshot",
        "token",
        "state_update",
        "state_snapshot",
        "done",
    ]
    assert items[2] is result and items[3] is usage
    assert items[6]["kxcz_deliverables"] == items[-1]["kxcz_deliverables"] == [card]


@pytest.mark.parametrize(
    "question",
    [
        "应收12万，到账11万，请给我两张测算小表。",
        "最后一问压成一句能说出口的话。",
        "只有半天，资料不能带走，安排顾问进场，说明怎么验收。",
        "原件不能带走，现场核哪一笔，怎么验收？",
        "收口压成一句话。",
        "给我一条会后微信。",
    ],
)
async def test_short_followups_wait_for_the_graph_without_inventing_missing_history(question):
    messages = [{"role": "user", "content": question}]
    final = "张总，咱们先对这一笔到账。"
    state = {"type": "state_update", "node": "model", "data": {"messages": [AIMessage(final)]}}
    stream = events(token("先算利润。"), state, state, {"type": "done"})
    items = [item async for item in chinese_reply_stream(stream, messages=messages)]
    assert visible(items) == final
    interrupted = events(token("推测的旧数。"), {"type": "error"})
    assert [item async for item in chinese_reply_stream(interrupted, messages=messages)] == [
        {"type": "error"}
    ]


async def test_attachment_and_unrelated_dashboard_turns_keep_immediate_streaming():
    q = "给我一条微信。"
    for msg in [
        HumanMessage(q, additional_kwargs={"octop_inbound_attachments": [{"kind": "file"}]}),
        {"role": "user", "content": q, "additional_kwargs": {"octop_composer_context": True}},
        {
            "role": "user",
            "content": q,
            "metadata": {"octop_inbound_attachments": [{"name": "文件"}]},
        },
        {"role": "user", "content": q, "attachments": ["文件"]},
        {"role": "user", "content": q, "additional_kwargs": {"lc_source": "summarization"}},
        {"role": "user", "content": "今天几点进场？"},
        HumanMessage("先说进场流程。"),
        {"role": "user", "content": "你好"},
    ]:
        first = token("收到。")
        stream = chinese_reply_stream(events(first), messages=[msg])
        assert await anext(stream) is first


@pytest.mark.parametrize(
    "end", [None, "done", "error", "hitl_required", "approval_required", "interrupt"]
)
@pytest.mark.parametrize("with_draft", [False, True])
async def test_missing_copy_commit_notifies_once_unless_error_or_approval(end, with_draft):
    messages = [
        {
            "role": "user",
            "content": "最后一问压成一句话。",
            "id": "m",
            "metadata": {"channel": "chat"},
        }
    ]
    raw = [token("未核实的草稿。")] if with_draft else []
    if end:
        raw.append({"type": end})
    if end not in (None, "done"):
        raw.append({"type": "done"})
    frames = [e async for e in chinese_reply_stream(events(*raw), messages=messages)]
    assert [e for e in frames if e["type"] != "token"] == [e for e in raw if e["type"] != "token"]
    if end in (None, "done"):
        assert visible(frames).count("请重试") == 1 and "草稿" not in visible(frames)
    else:
        assert not visible(frames)


async def test_dict_only_copy_never_rewrites_a_final_answer_or_selects_a_previous_user():
    msg = {
        "role": "user",
        "content": "给我一条会后微信。",
        "additional_kwargs": {"customer_id": "new"},
    }
    state = {
        "type": "state_update",
        "node": "model",
        "data": {"messages": [AIMessage("李总，您好。")]},
    }
    for messages in [msg, [msg], [HumanMessage("上一位老板的要求。"), msg]]:
        stream = events(token("张总，您好。"), state, {"type": "done"})
        frames = [e async for e in chinese_reply_stream(stream, messages=messages)]
        assert visible(frames) == "李总，您好。"
    other = [HumanMessage("给我一条会后微信。"), {"role": "user", "content": "换个客户。"}]
    frames = [e async for e in chinese_reply_stream(events(token("李总，您好。")), messages=other)]
    assert visible(frames) == "李总，您好。"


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
