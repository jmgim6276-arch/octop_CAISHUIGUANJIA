"""Behavior at the adviser/graph seam. No benchmark questions or stored model answers."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import MagicMock

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from octop.infra.agents.middleware.adviser import AdviserMiddleware, adviser_session
from octop.infra.agents.middleware.chinese_output import ChineseOutputMiddleware
from octop.infra.agents.threads.adviser_case import ROLES, Case, Plan, scoped_messages
from octop.infra.agents.threads.chinese_stream import chinese_reply_stream

CASE = {
    "kind": "decision",
    "objective": "比较资源",
    "methods": ["unknown"],
    "facts": [
        {"turn": 1, "quote": "有12张纸", "status": "有效"},
        {"turn": 1, "quote": "每本用3张", "status": "有效"},
        {"turn": 2, "quote": "100", "status": "有效"},
        {"turn": 1, "quote": "先前5张的说法作废", "status": "撤回"},
    ],
    "calculations": [
        ["最多册数", "12", "/", "3"],
        ["核回", "#1", "*", "3"],
        ["已撤销", "5", "+", "3"],
        ["无来源", "100", "*", "12"],
        ["无效", "#4", "+", "3"],
    ],
}
Q = "有12张纸，每本用3张，先前5张的说法作废。"
PASS = {"decision": "pass", "issues": []}
REJECT = {"decision": "revise", "issues": ["未交代适用条件"]}
USAGE = {"input_tokens": 2, "output_tokens": 3, "total_tokens": 5}


def ask(*messages):
    return ModelRequest(
        model=MagicMock(),
        tools=[],
        messages=list(messages) or [HumanMessage(Q)],
        system_message=SystemMessage("正常系统指引"),
        state={},
        runtime=MagicMock(),
    )


def sequence(*outputs):
    calls = []

    async def handle(request):
        calls.append(request)
        item = outputs[len(calls) - 1]
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, dict):
            item = json.dumps(item, ensure_ascii=False)
        return ModelResponse(
            result=[item if isinstance(item, AIMessage) else AIMessage(item, usage_metadata=USAGE)]
        )

    return calls, handle


def test_sources_and_decimal_receipts_are_closed_under_valid_references():
    case = Case.ground(Plan.model_validate(CASE), [Q], {})
    assert case.plan.methods == []
    assert len(case.plan.facts) == 3
    assert case.rejected == 4
    assert case.calculations == ("#1 最多册数 12 / 3 = 4", "#2 核回 #1 * 3 = 12")
    assert not case.plan.calculations


def test_customer_partition_is_contiguous():
    x = HumanMessage("旧内容", additional_kwargs={"customer_id": "A"})
    y = HumanMessage("其他资料", additional_kwargs={"customer_id": "B"})
    z = HumanMessage("新内容", additional_kwargs={"customer_id": "A"})
    assert scoped_messages([x, AIMessage("旧答"), y, AIMessage("其他答"), z]) == [z]
    assert scoped_messages([x, HumanMessage(Q)]) == [HumanMessage(Q)]


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ROLES)
async def test_plan_review_repair_only_commits_reverified_answer(role):
    middleware = AdviserMiddleware(role)
    calls, handler = sequence(CASE, "初稿", REJECT, "按现有用量可制作四本。", PASS)
    with adviser_session() as turn:
        answer = (await middleware.awrap_model_call(ask(), handler)).result[0]
    assert turn.finished and answer.text == "按现有用量可制作四本。"
    assert answer.additional_kwargs["adviser_review"]["status"] == "repaired"
    assert answer.usage_metadata["total_tokens"] == 25
    assert len(calls) == 5
    assert all(not calls[n].tools and calls[n].tool_choice is None for n in (0, 2, 3, 4))
    assert "12 / 3 = 4" in calls[1].messages[-1].text
    assert "unknown" not in calls[1].messages[-1].text


@pytest.mark.asyncio
async def test_tool_observation_reuses_case_never_replays_action():
    middleware = AdviserMiddleware(next(iter(ROLES)))
    tool = AIMessage(
        "", tool_calls=[{"name": "read_file", "id": "t1", "args": {}}], usage_metadata=USAGE
    )
    calls, handler = sequence(CASE, tool, "结论。", PASS)
    with adviser_session():
        first = (await middleware.awrap_model_call(ask(), handler)).result[0]
        assert first.tool_calls == tool.tool_calls and first.usage_metadata["total_tokens"] == 10
        r = ToolMessage(
            "读取成功", name="read_file", tool_call_id="t1", artifact={"private": "hidden"}
        )
        last = await middleware.awrap_model_call(ask(HumanMessage(Q), first, r), handler)
        assert last.result[0].usage_metadata["total_tokens"] == 10
    assert len(calls) == 4 and "读取成功" in calls[-1].messages[-1].text
    assert "hidden" not in calls[-1].messages[-1].text


@pytest.mark.asyncio
async def test_failed_recheck_never_publishes_a_known_bad_decision():
    middleware = AdviserMiddleware(next(iter(ROLES)))
    calls, handler = sequence(CASE, "原始草稿", REJECT, "不可靠草稿", REJECT)
    with adviser_session():
        reply = (await middleware.awrap_model_call(ask(), handler)).result[0]
    assert reply.additional_kwargs["adviser_review"]["status"] == "blocked"
    assert "草稿" not in reply.text and len(calls) == 5


@pytest.mark.asyncio
async def test_empty_planning_response_does_not_disable_review():
    middleware = AdviserMiddleware(next(iter(ROLES)))
    calls, handler = sequence("不合规的结构", "业务答复", PASS)
    with adviser_session():
        reply = (await middleware.awrap_model_call(ask(), handler)).result[0]
    assert reply.text == "业务答复" and not reply.additional_kwargs["adviser_review"]["planned"]
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_stream_only_emits_committed_prose_and_preserves_interrupts():
    with adviser_session() as turn:

        async def events():
            turn.active = True
            for part in ("内部规划", "有错误的草稿", "审阅数据"):
                yield {"type": "token", "node": "model", "content": part}
            yield {
                "type": "state_update",
                "node": "model",
                "data": {"messages": [AIMessage("最终结果")]},
            }
            yield {"type": "done"}

        frames = [i async for i in chinese_reply_stream(events(), adviser=turn)]
        assert [c["content"] for c in frames if c["type"] == "token"] == ["最终结果"]

        async def interrupted():
            yield {"type": "token", "content": "不应出现"}
            yield {"type": "hitl_required"}

        assert [i async for i in chinese_reply_stream(interrupted(), adviser=turn)] == [
            {"type": "hitl_required"}
        ]


@pytest.mark.asyncio
async def test_sessions_isolate_parallel_work_and_propagate_cancellation():
    middleware = AdviserMiddleware(next(iter(ROLES)))

    async def run(label):
        with adviser_session() as turn:
            await asyncio.sleep(0)
            _, handler = sequence({**CASE, "objective": label}, "业务答复", PASS)
            await middleware.awrap_model_call(ask(), handler)
            return turn.case.plan.objective

    assert await asyncio.gather(run("甲"), run("乙")) == ["甲", "乙"]
    with adviser_session():
        _, handler = sequence(CASE, "原稿", asyncio.CancelledError())
        with pytest.raises(asyncio.CancelledError):
            await middleware.awrap_model_call(ask(), handler)
    calls, handler = sequence("直接返回")
    await middleware.awrap_model_call(ask(), handler)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_adviser_no_longer_invokes_legacy_copy_editor(monkeypatch):
    def unexpected(*args):
        pytest.fail("Legacy rewriting must not run after approval")

    monkeypatch.setattr(
        "octop.infra.agents.middleware.chinese_output.business_reply_text", unexpected
    )
    _, handler = sequence("已审阅的正文。")
    reply = await ChineseOutputMiddleware(adviser=True).awrap_model_call(ask(), handler)
    assert reply.result[0].text == "已审阅的正文。"


@pytest.mark.asyncio
async def test_truncated_draft_and_empty_attachment_are_not_decisions():
    middleware = AdviserMiddleware(next(iter(ROLES)))
    partial = AIMessage("半句话", response_metadata={"finish_reason": "length"})
    _, handler = sequence(CASE, partial)
    with adviser_session():
        result = (await middleware.awrap_model_call(ask(), handler)).result[0]
        assert result.additional_kwargs["adviser_review"]["status"] == "incomplete"
        assert "半句话" not in result.text
    calls, handler = sequence("请指定任务。")
    attachment = HumanMessage(
        "[附件] sample", additional_kwargs={"octop_inbound_attachments": [{}]}
    )
    with adviser_session() as turn:
        await middleware.awrap_model_call(ask(HumanMessage(Q), attachment), handler)
        assert len(calls) == 1 and not turn.active


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [False, True])
async def test_private_phases_leave_room_for_output_without_overriding_the_user(
    monkeypatch, explicit
):
    from langchain_openai import ChatOpenAI

    from octop.infra.agents.middleware.reasoning import CONFIG_KEY

    model = ChatOpenAI(model="qwen3.8-flash", api_key="dummy")
    cfg = {"model": "kxcz-company/qwen3.8-flash"}
    if explicit:
        cfg[CONFIG_KEY] = {"extra_body": {"enable_thinking": True}}
    monkeypatch.setattr(
        "octop.infra.agents.middleware.adviser.runtime_config", lambda _: {"configurable": cfg}
    )
    calls, handler = sequence(CASE, "初稿", REJECT, "修订", PASS)
    with adviser_session():
        await AdviserMiddleware(next(iter(ROLES))).awrap_model_call(
            ask().override(model=model), handler
        )
    assert calls[1].model is model and not model.extra_body
    if explicit:
        assert all(call.model is model for call in calls)
    else:
        assert [(call.model.extra_body or {}).get("thinking_budget") for call in calls] == [
            1024,
            None,
            2048,
            2048,
            2048,
        ]


@pytest.mark.asyncio
async def test_attachment_fallback_cannot_reintroduce_a_previous_customer():
    middleware = AdviserMiddleware(next(iter(ROLES)))
    previous = HumanMessage("旧项目", additional_kwargs={"customer_id": "A"})
    attachment = HumanMessage(
        "[附件] sample",
        additional_kwargs={"customer_id": "B", "octop_inbound_attachments": [{}]},
    )
    calls, handler = sequence("请指定任务。")
    with adviser_session() as turn:
        await middleware.awrap_model_call(ask(previous, AIMessage("旧结论"), attachment), handler)
        assert not turn.active
    assert len(calls) == 1 and calls[0].messages == [attachment]


@pytest.mark.asyncio
@pytest.mark.parametrize("ending", ["done", None, "error", "interrupt", "approval_required"])
async def test_missing_commit_signals_once_without_revealing_private_output(ending):
    async def events():
        yield {"type": "token", "content": "内部草稿"}
        if ending:
            yield {"type": ending}

    with adviser_session() as turn:
        turn.active = True
        frames = [i async for i in chinese_reply_stream(events(), adviser=turn)]
    tokens = [c["content"] for c in frames if c["type"] == "token"]
    assert tokens == (["未收到最终答复，请重试。"] if ending in ("done", None) else [])


def test_offline_text_only_restricts_tools_without_imposing_legacy_answers(monkeypatch):
    from octop.infra.agents.middleware import task_tool_selection as selection

    monkeypatch.setattr(selection, "runtime_config", lambda _: {"configurable": {}})
    tools = [{"name": name} for name in ("read_file", "write_file", "edit_file", "task", "execute")]
    request = ask(HumanMessage("仅依据给定数据，不联网，只在聊天，不生成文件。")).override(
        tools=tools
    )
    result = selection.select_task_tools(request, adviser=True)
    assert result.tools == tools[:1]
    assert result.system_message == request.system_message


@pytest.mark.parametrize("status", ["blocked", "unverified", "incomplete"])
def test_failure_diagnostic_is_never_published_as_a_document(tmp_path, monkeypatch, status):
    from octop.infra.agents.middleware import manuscript

    def unexpected(*args, **kwargs):
        pytest.fail("A failed review must not trigger publication")

    monkeypatch.setattr(manuscript.TurnDeliverables, "manuscript", unexpected)
    request = ask(HumanMessage("请将咨询方案整理成 Word 文档。"))
    message = AIMessage(
        "本轮答复不完整，暂不交付结论。", additional_kwargs={"adviser_review": {"status": status}}
    )
    response = ModelResponse(result=[message])
    publisher = manuscript.ManuscriptMiddleware(tmp_path, "test")
    assert publisher._finish(request, response, "t") is response


@pytest.mark.asyncio
async def test_retry_after_transient_failure_still_reviews_the_new_answer():
    middleware = AdviserMiddleware(next(iter(ROLES)))
    calls, handler = sequence(CASE, "内部草稿", RuntimeError("retry"), "新答复", PASS)
    with adviser_session() as turn:
        with pytest.raises(RuntimeError):
            await middleware.awrap_model_call(ask(), handler)
        assert not turn.finished
        answer = (await middleware.awrap_model_call(ask(), handler)).result[0]
    assert len(calls) == 5 and answer.text == "新答复"
    assert answer.additional_kwargs["adviser_review"]["status"] == "passed"


@pytest.mark.asyncio
async def test_incomplete_review_does_not_promote_unchecked_text_or_replay_the_main_call():
    import httpx
    from openai import APIConnectionError

    middleware = AdviserMiddleware(next(iter(ROLES)))
    failure = APIConnectionError(request=httpx.Request("POST", "https://invalid.example/"))
    calls, handler = sequence(CASE, "草稿", {**REJECT, "clarify": "未授权承诺"}, "修订稿", failure)
    with adviser_session():
        answer = (await middleware.awrap_model_call(ask(), handler)).result[0]
    assert len(calls) == 5 and answer.additional_kwargs["adviser_review"]["status"] == "unverified"
    assert "未授权承诺" not in answer.text and "修订稿" not in answer.text
