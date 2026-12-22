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


def _adapter(monkeypatch, catalog, reply, *, primary=PRIMARY):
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
