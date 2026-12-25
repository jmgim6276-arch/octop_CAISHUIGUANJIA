"""Exercise the actual company resolver and SDK at an isolated HTTP boundary."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

import httpx
import pytest
from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI
from openai import AsyncOpenAI, OpenAI
from pydantic import SecretStr

from octop.infra.agents.providers import company_runtime, company_throttle
from octop.infra.agents.providers.company_throttle import CompanyCallStopped
from octop.infra.company_accounts.model_client import COMPANY_CREDENTIAL_MARKER

PRIMARY = "qwen3.8-flash"
BACKUP = "qwen3.7-flash"


def _entry(name, *, enabled=True, modality="text"):
    return SimpleNamespace(id=name, input=[modality], enabled=enabled)


def _adapter(monkeypatch, catalog, reply, *, primary=PRIMARY, meter=None):
    endpoint = "https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
    credential = SimpleNamespace(
        api_key=SecretStr("st-fixture"),
        base_url=endpoint,
        catalog=SimpleNamespace(models=catalog),
    )
    issue = AsyncMock(return_value=credential)
    services = SimpleNamespace(
        company_client=SimpleNamespace(models=SimpleNamespace(credential=issue))
    )
    if meter is not None:
        credential.usage_ticket = SecretStr("fixture-ticket")
        services.company_client.usage_queue = meter
    resolver = company_runtime.CompanyCredentialResolver(services, asyncio.get_running_loop(), 73)
    requests = []

    def handle(request):
        assert request.url == endpoint + "/chat/completions"
        assert request.headers["Authorization"] == "Bearer st-fixture"
        body = json.loads(request.content)
        requests.append(body)
        return reply(len(requests), body)

    monkeypatch.setattr(
        company_runtime,
        "AsyncOpenAI",
        lambda **kw: AsyncOpenAI(
            **kw, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle))
        ),
    )
    monkeypatch.setattr(
        company_runtime,
        "OpenAI",
        lambda **kw: OpenAI(**kw, http_client=httpx.Client(transport=httpx.MockTransport(handle))),
    )
    original = ChatOpenAI(model=primary, api_key=COMPANY_CREDENTIAL_MARKER, base_url=endpoint)
    return company_runtime.credential_model(original, resolver), requests, issue


@pytest.fixture
def clock(monkeypatch):
    """A switch must not consume even the first retry delay, regardless of host load."""
    now = [100.0]

    def advance(delay):
        now[0] += delay

    async def asleep(delay):
        advance(delay)

    monkeypatch.setattr(
        company_throttle, "time", SimpleNamespace(monotonic=lambda: now[0], sleep=advance)
    )
    monkeypatch.setattr(company_throttle, "asyncio", SimpleNamespace(sleep=asleep))
    return now


def _limited(code="Throttling.RateQuota", message="fixture"):
    return httpx.Response(429, json={"error": {"code": code, "message": message}})


def _frame(model, delta):
    payload = {
        "id": "sample",
        "created": 1,
        "object": "chat.completion.chunk",
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
    }
    return "data: " + json.dumps(payload) + "\n\n"


def _stream(data):
    return httpx.Response(200, text=data, headers={"content-type": "text/event-stream"})


def _success(body, *, tools=None):
    message = {"role": "assistant", "content": "完成"}
    if body.get("stream"):
        return _stream(_frame(body["model"], message) + "data: [DONE]\n\n")
    if tools:
        message = {"role": "assistant", "content": None, "tool_calls": tools}
    return httpx.Response(
        200,
        json={
            "id": "sample",
            "created": 1,
            "object": "chat.completion",
            "model": body["model"],
            "choices": [
                {"index": 0, "message": message, "finish_reason": "tool_calls" if tools else "stop"}
            ],
        },
    )


@pytest.mark.parametrize("sync", [True, False])
@pytest.mark.parametrize("streaming", [True, False])
async def test_switch_keeps_member_context_and_tools_and_respects_cooldown(
    monkeypatch, clock, sync, streaming
):
    model, requests, issue = _adapter(
        monkeypatch,
        [_entry(PRIMARY), _entry(BACKUP)],
        lambda n, body: _limited() if n == 1 else _success(body),
    )

    def receipt(amount: int) -> str:
        """记录收款。"""
        pytest.fail("the SDK must only consume the recorded result")

    bound = model.bind_tools([receipt])
    messages = [
        SystemMessage("按凭证核对"),
        HumanMessage("记录十元并汇总"),
        AIMessage(content="", tool_calls=[{"name": "receipt", "args": {"amount": 10}, "id": "a"}]),
        ToolMessage(content="已记账", tool_call_id="a"),
    ]
    if streaming:
        if sync:
            result = await asyncio.to_thread(
                lambda: "".join(c.content for c in bound.stream(messages))
            )
        else:
            result = "".join([c.content async for c in bound.astream(messages)])
    else:
        response = (
            await asyncio.to_thread(bound.invoke, messages)
            if sync
            else await bound.ainvoke(messages)
        )
        result = response.content
    assert result == "完成"
    assert [body["model"] for body in requests] == [PRIMARY, BACKUP]
    first, second = requests
    assert first["messages"][-1]["content"] == "已记账"
    assert first["tools"][0]["function"]["name"] == "receipt"
    assert first["messages"] == second["messages"]
    assert first["tools"] == second["tools"]
    assert first.get("stream", False) == second.get("stream", False) == streaming
    assert clock[0] == 100

    await model.ainvoke("另一项独立核对")
    assert [body["model"] for body in requests] == [PRIMARY, BACKUP, BACKUP]
    assert clock[0] == 100
    clock[0] += 65
    await model.ainvoke("再核对一次")
    assert requests[-1]["model"] == model.model_name == PRIMARY
    assert issue.await_count and all(args == call(73) for args in issue.await_args_list)


async def test_flagship_then_enhanced_then_other_with_three_attempts_total(monkeypatch, clock):
    models = [PRIMARY, "qwen3.6-plus", "qwen3.8-max", "qwen4-max", "qwen3.7-plus", "qwen3.7-max"]
    model, requests, _ = _adapter(
        monkeypatch,
        list(map(_entry, models)),
        lambda *_: _limited("Throttling.ResourceExhausted"),
        primary="qwen4-max",
    )
    with pytest.raises(CompanyCallStopped):
        await model.ainvoke("核算")
    names = [body["model"] for body in requests]
    assert names == ["qwen4-max", "qwen3.7-plus", PRIMARY]
    assert clock[0] == 100


@pytest.mark.parametrize("other", ["kimi-k2.5", "deepseek-v3.2", "qwen3.8-flash"])
async def test_other_published_bailian_model_can_complete_after_two_busy_tiers(
    monkeypatch, clock, other
):
    model, requests, _ = _adapter(
        monkeypatch,
        [_entry(other), _entry("qwen3.8-max"), _entry("qwen3.6-plus"), _entry("qwen4-max")],
        lambda n, body: _limited() if n < 3 else _success(body),
        primary="qwen4-max",
    )
    assert (await model.ainvoke("汇总税额")).content == "完成"
    assert [body["model"] for body in requests] == ["qwen4-max", "qwen3.6-plus", other]
    assert all(body["messages"] == requests[0]["messages"] for body in requests)
    assert clock[0] == 100


@pytest.mark.parametrize("changed", ["image", "limits", "removed_primary"])
async def test_refreshed_credential_rechecked_before_attempt_is_metered(
    monkeypatch, clock, changed
):
    from unittest.mock import Mock

    from octop.infra.agents.providers.bailian_limits import ModelLimits

    primary = _entry("qwen4-max")
    backup = _entry("qwen3.7-plus")
    primary.input.append("image")
    backup.input.append("image")
    meter = Mock()
    model, requests, issue = _adapter(
        monkeypatch, [primary, backup], lambda *_: _limited(), primary=primary.id, meter=meter
    )
    first = issue.return_value
    refreshed = SimpleNamespace(**vars(first))
    if changed == "image":
        refreshed.catalog = SimpleNamespace(models=[primary, _entry(backup.id)])
    elif changed == "limits":
        refreshed.model_limits = {
            backup.id: ModelLimits(context_window=128, max_input_tokens=80, max_output_tokens=48)
        }
    else:
        refreshed.catalog = SimpleNamespace(models=[backup])
    issue.side_effect = [first, refreshed]
    message = HumanMessage(
        content=[
            {"type": "text", "text": "发票"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
        ]
    )
    with pytest.raises(CompanyCallStopped):
        await model.ainvoke([message], max_tokens=128)
    assert [body["model"] for body in requests] == [primary.id]
    assert meter.start.call_count == 1
    meter.discard_rejected.assert_called_once()
    meter.finish.assert_not_called()


async def test_explicit_lightweight_selection_first_then_flagship_on_busy(monkeypatch, clock):
    model, requests, _ = _adapter(
        monkeypatch,
        [_entry(PRIMARY), _entry(BACKUP), _entry("qwen3.7-plus"), _entry("qwen3.8-max")],
        lambda n, body: _limited() if n == 1 else _success(body),
    )
    await model.ainvoke("使用选中的型号")
    await model.ainvoke("冷却中")
    clock[0] += 65
    await model.ainvoke("恢复后")
    assert [body["model"] for body in requests] == [PRIMARY, "qwen3.8-max", "qwen3.8-max", PRIMARY]


@pytest.mark.parametrize("other", ["kimi-k2.5", "deepseek-v3.2"])
async def test_avoid_shorter_context_or_unknown_limits_for_long_tasks(monkeypatch, clock, other):
    model, requests, _ = _adapter(
        monkeypatch,
        [_entry("qwen4-max"), _entry(other), _entry("qwen3.8-max")],
        lambda n, body: _limited() if n == 1 else _success(body),
        primary="qwen4-max",
    )
    await model.ainvoke("税" * 90_000)
    assert [body["model"] for body in requests] == ["qwen4-max", "qwen3.8-max"]


@pytest.mark.parametrize("allowed", ["qwen3.6-flash", "qwen3.5-flash", None])
async def test_never_uses_personal_retired_or_incompatible_models(monkeypatch, clock, allowed):
    catalog = [
        _entry(PRIMARY),
        _entry("personal/" + BACKUP),
        _entry("qwen3.8-max", enabled=False),
        _entry(BACKUP, enabled=False),
        _entry("qwen3.9-flash", enabled=False),
    ]
    if allowed:
        catalog.append(_entry(allowed))
    else:
        catalog.append(_entry("qwen3.6-flash", modality="image"))
    model, requests, _ = _adapter(
        monkeypatch,
        catalog,
        lambda _, body: _success(body) if body["model"] == allowed else _limited(),
    )
    if allowed:
        assert (await model.ainvoke("核对")).content == "完成"
        assert [body["model"] for body in requests] == [PRIMARY, allowed]
    else:
        with pytest.raises(CompanyCallStopped):
            await model.ainvoke("核对")
        assert [body["model"] for body in requests] == [PRIMARY] * 3


@pytest.mark.parametrize("image", [False, True])
async def test_mixed_catalog_respects_actual_content_and_output_limit(monkeypatch, clock, image):
    primary = _entry("qwen4-max")
    primary.input.append("image")
    text_only = _entry("qwen3.7-plus")
    visual = _entry("qwen3.8-flash")
    visual.input.append("image")
    model, requests, _ = _adapter(
        monkeypatch,
        [primary, text_only, _entry("qwen3.6-flash"), visual],
        lambda n, body: _limited() if n == 1 else _success(body),
        primary=primary.id,
    )
    parts = [{"type": "text", "text": "核对单据"}]
    if image:
        parts.append({"type": "image_url", "image_url": {"url": "https://example.invalid/1.png"}})
    await model.ainvoke([HumanMessage(content=parts)], max_tokens=70_000)
    assert [x["model"] for x in requests] == [primary.id, visual.id if image else text_only.id]
    assert requests[0]["messages"] == requests[1]["messages"]


async def test_long_retry_after_switches_without_waiting_and_does_not_shorten_cooldown(
    monkeypatch, clock
):
    def reply(n, body):
        if n == 1:
            response = _limited()
            response.headers["Retry-After"] = "55"
            return response
        return _success(body)

    model, requests, _ = _adapter(
        monkeypatch, [_entry(PRIMARY), _entry("qwen3.6-flash"), _entry("qwen3.7-plus")], reply
    )
    await model.ainvoke("核算", max_tokens=70_000)
    assert clock[0] == 100
    clock[0] += 30
    await model.ainvoke("重新核算", max_tokens=70_000)
    assert [x["model"] for x in requests] == [PRIMARY, "qwen3.7-plus", "qwen3.7-plus"]


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("PostpaidBillOverdue", "fixture"),
        ("BudgetLimitExceeded", "fixture"),
        ("insufficient_quota", "Free allocated quota exceeded."),
        ("CommodityNotPurchased", "fixture"),
        ("unknown_rejection", "fixture"),
    ],
)
async def test_nontransient_rejections_never_switch(monkeypatch, code, message):
    model, requests, _ = _adapter(
        monkeypatch,
        [_entry(PRIMARY), _entry(BACKUP)],
        lambda *_: _limited(code, message),
    )
    with pytest.raises(CompanyCallStopped):
        await model.ainvoke("核查")
    assert [body["model"] for body in requests] == [PRIMARY]


async def test_no_switch_after_stream_started(monkeypatch):
    model, requests, _ = _adapter(
        monkeypatch,
        [_entry(PRIMARY), _entry(BACKUP)],
        lambda _, body: _stream(
            _frame(body["model"], {"role": "assistant", "content": "第一段"})
            + 'data: {"error":{"code":"limit_requests","message":"fixture"}}\n\n'
        ),
    )
    emitted = []
    with pytest.raises(CompanyCallStopped):
        async for chunk in model.astream("继续"):
            emitted.append(chunk.content)
    assert emitted == ["第一段"]
    assert [body["model"] for body in requests] == [PRIMARY]


async def test_switch_at_followup_never_replays_completed_business_tool(monkeypatch, clock):
    ledger = []

    def record_payment(amount: int) -> str:
        """登记一笔付款。"""
        ledger.append(amount)
        return "已登记"

    def reply(n, body):
        if n == 1:
            tool = {
                "id": "operation",
                "type": "function",
                "function": {"name": "record_payment", "arguments": '{"amount":20}'},
            }
            return _success(body, tools=[tool])
        return _limited() if n == 2 else _success(body)

    model, requests, _ = _adapter(monkeypatch, [_entry(PRIMARY), _entry(BACKUP)], reply)
    agent = create_agent(model=model, tools=[record_payment])
    result = await agent.ainvoke({"messages": [HumanMessage("登记二十元")]})
    assert result["messages"][-1].content == "完成"
    assert ledger == [20]
    assert [body["model"] for body in requests] == [PRIMARY, PRIMARY, BACKUP]
    assert requests[1]["messages"] == requests[2]["messages"]
    assert requests[2]["messages"][-1]["tool_call_id"] == "operation"


@pytest.mark.parametrize("sync", [True, False])
@pytest.mark.parametrize("busy", [1, 2])
async def test_stream_usage_after_switch_and_during_cooldown(monkeypatch, clock, sync, busy):
    """The last SSE frame belongs to the actual dispatch, even with no choices."""
    from unittest.mock import Mock

    route = ["qwen4-max", "qwen3.7-plus", "qwen3.8-flash"]
    meter = Mock()
    meter.start.side_effect = [f"e{i}" for i in range(busy + 2)]

    def reply(n, body):
        assert body["stream_options"]["include_usage"] is True
        if n <= busy:
            return _limited()
        usage = {"prompt_tokens": 13, "completion_tokens": 6, "total_tokens": 19}
        end = {
            "id": "sample",
            "created": 1,
            "model": body["model"],
            "object": "chat.completion.chunk",
            "choices": [],
            "usage": usage,
        }
        return _stream(
            _frame(body["model"], {"role": "assistant", "content": "完成"})
            + "data: "
            + json.dumps(end)
            + "\n\ndata: [DONE]\n\n"
        )

    model, requests, _ = _adapter(
        monkeypatch, list(map(_entry, reversed(route))), reply, primary=route[0], meter=meter
    )
    model.stream_usage = True
    for _ in range(2):
        if sync:
            chunks = await asyncio.to_thread(lambda: list(model.stream("核对")))
        else:
            chunks = [chunk async for chunk in model.astream("核对")]
        assert "".join(chunk.content for chunk in chunks) == "完成"

    expected = [*route[:busy], route[busy], route[busy]]
    assert [body["model"] for body in requests] == expected
    assert [row.args[1] for row in meter.start.call_args_list] == expected
    assert meter.discard_rejected.call_args_list == [call(f"e{i}") for i in range(busy)]
    assert [row.args[0] for row in meter.finish.call_args_list] == [f"e{busy}", f"e{busy + 1}"]
    for row in meter.finish.call_args_list:
        sample = row.args[1]
        assert (sample["input_tokens"], sample["output_tokens"], sample["total_tokens"]) == (
            13,
            6,
            19,
        )
    assert model.model_name == route[0]


@pytest.mark.asyncio
async def test_integrated_usage_follows_the_actual_fallback(monkeypatch, clock):
    from unittest.mock import Mock

    meter = Mock()
    meter.start.side_effect = ["primary-event", "fallback-event"]

    def reply(n, body):
        if n == 1:
            return _limited()
        data = _success(body).json()
        data["usage"] = {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16}
        return httpx.Response(200, json=data)

    model, requests, issue = _adapter(
        monkeypatch, [_entry(PRIMARY), _entry(BACKUP)], reply, meter=meter
    )
    result = await model.ainvoke([HumanMessage("本机测试")])
    assert result.content == "完成"
    assert [e.args[1] for e in meter.start.call_args_list] == [PRIMARY, BACKUP]
    meter.discard_rejected.assert_called_once_with("primary-event")
    meter.finish.assert_called_once()
    assert meter.finish.call_args.args[0] == "fallback-event"
    assert meter.finish.call_args.args[1]["total_tokens"] == 16


@pytest.mark.parametrize(
    "case", ["timeout", "disconnect", "unauthorized", "unknown", "usage", "partial", "stream"]
)
async def test_uncertain_usage_never_discards_event(monkeypatch, clock, case):
    from unittest.mock import Mock

    meter = Mock()

    def reply(n, body):
        if case == "timeout":
            raise httpx.ReadTimeout("timeout")
        if case == "disconnect":
            raise httpx.ReadError("connection closed")
        if case == "unauthorized":
            return httpx.Response(401, json={"error": {"code": "limit_requests"}})
        if case == "unknown":
            return _limited("unknown")
        if case == "usage":
            return httpx.Response(
                429, json={"error": {"code": "limit_requests"}, "usage": {"total_tokens": 3}}
            )
        chunk = (
            _frame(body["model"], {"role": "assistant", "content": "partial"})
            if case == "partial"
            else ""
        )
        return _stream(chunk + 'data: {"error":{"code":"limit_requests","message":"fixture"}}\n\n')

    model, requests, _ = _adapter(
        monkeypatch, [_entry(PRIMARY), _entry(BACKUP)], reply, meter=meter
    )
    from openai import APIError

    with pytest.raises((CompanyCallStopped, APIError)):
        if case in ("partial", "stream"):
            async for _ in model.astream("核对"):
                pass
        else:
            await model.ainvoke("核对")
    assert requests
    assert meter.start.called
    meter.discard_rejected.assert_not_called()


def test_rejection_removes_only_one_local_empty_event_and_preserves_real_usage(tmp_path):
    from octop.infra.db.migrate import run_migrations
    from octop.infra.db.pool import SqlitePool
    from octop.infra.db.repos.company_usage_queue import UsageQueue

    db = SqlitePool(tmp_path / "usage.db")
    try:
        run_migrations(db)
        queue = UsageQueue(db, "local")
        other = UsageQueue(db, "other")
        queue.register("receipt", 100)
        rejected = queue.start("receipt", PRIMARY, "example", 10)
        accepted = queue.start("receipt", BACKUP, "example", 10)
        queue.finish(accepted, {"input_tokens": 12, "output_tokens": 4, "total_tokens": 16})
        queue.discard_rejected(accepted)
        other.discard_rejected(rejected)
        delivery = queue.take(200)
        assert [e["event_id"] for e in delivery.events] == [accepted]
        queue.ack(delivery)
        assert queue.take(200) is None
        queue.discard_rejected(rejected)
        queue.discard_rejected(rejected)
        final = queue.take(200)
        assert final.events == []
        assert final.final_count == 1
        queue.ack(final)
        assert queue.pending_count() == 0
    finally:
        db.close()
