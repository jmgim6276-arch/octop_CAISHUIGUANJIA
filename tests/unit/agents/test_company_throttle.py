"""Exercise the company adapter through the SDK and the real outer retry middleware."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from langchain.agents.middleware import ModelRequest
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from openai import AsyncOpenAI, OpenAI
from pydantic import SecretStr

from octop.i18n.domains.stream import format_stream_error
from octop.infra.agents.middleware.model_failover import SafeModelFailoverMiddleware
from octop.infra.agents.providers import company_runtime, company_throttle
from octop.infra.agents.providers.company_throttle import CompanyCallStopped, ModelPressure
from octop.infra.agents.providers.health import ModelHealthRegistry
from octop.infra.company_accounts.model_client import COMPANY_CREDENTIAL_MARKER
from octop.infra.metrics import Metrics


@pytest.fixture
def counters(monkeypatch):
    metrics = Metrics()
    monkeypatch.setattr(company_throttle, "METRICS", metrics)
    return metrics


def _model(monkeypatch, handler, name):
    endpoint = "https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
    credential = SimpleNamespace(api_key=SecretStr("st-private"), base_url=endpoint)
    resolver = SimpleNamespace(
        pressure=ModelPressure(),
        user_id=lambda: 123,
        resolve=AsyncMock(return_value=credential),
        resolve_sync=lambda model: credential,
    )
    monkeypatch.setattr(
        company_runtime,
        "AsyncOpenAI",
        lambda **kw: AsyncOpenAI(
            **kw, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        ),
    )
    monkeypatch.setattr(
        company_runtime,
        "OpenAI",
        lambda **kw: OpenAI(**kw, http_client=httpx.Client(transport=httpx.MockTransport(handler))),
    )
    original = ChatOpenAI(model=name, api_key=COMPANY_CREDENTIAL_MARKER, base_url=endpoint)
    return company_runtime.credential_model(original, resolver)


def _limited(code, message="private", **headers):
    return httpx.Response(429, headers=headers, json={"error": {"code": code, "message": message}})


def _sse(text):
    data = {
        "id": "test",
        "object": "chat.completion.chunk",
        "model": "sample",
        "created": 1,
        "choices": [
            {"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}
        ],
    }
    return "data: " + json.dumps(data) + "\n\n"


@pytest.mark.parametrize("streaming", [True, False])
@pytest.mark.parametrize("sync", [True, False])
async def test_one_transient_rejection_recovers(monkeypatch, streaming, sync, counters):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return _limited("Throttling.ResourceExhausted")
        if streaming:
            return httpx.Response(
                200,
                text=_sse("OK") + "data: [DONE]\n\n",
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "id": "test",
                "model": "sample",
                "created": 1,
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "OK"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    model = _model(monkeypatch, handler, f"recover-{sync}-{streaming}")
    if streaming:
        if sync:
            result = await asyncio.to_thread(
                lambda: "".join(c.content for c in model.stream("ping"))
            )
        else:
            result = "".join([c.content async for c in model.astream("ping")])
    else:
        msg = await asyncio.to_thread(model.invoke, "ping") if sync else await model.ainvoke("ping")
        result = msg.content
    assert result == "OK"
    assert len(calls) == 2
    assert calls[0].headers["X-DashScope-Wait-Timeout"] == "3"
    assert calls[1].headers["X-DashScope-Wait-Timeout"] == "0"
    snapshot = counters.snapshot()
    assert snapshot["company_model_429_total"] == 1
    assert snapshot["company_model_queued_total"] == 1
    assert snapshot["company_model_waiting"] == 0
    assert snapshot["company_model_retries_total"] == 1
    assert snapshot["company_model_recovered_total"] == 1


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("Throttling.RateQuota", 3),
        ("BudgetLimitExceeded", 1),
        ("free", 1),
        ("partial", 1),
        ("long", 1),
        ("sse-denied", 1),
        ("sse-unknown", 1),
        ("sse-rate", 3),
    ],
)
async def test_retry_budget_is_shared_with_outer_middleware(
    monkeypatch, case, expected, caplog, counters
):
    calls = []
    emitted = []

    def handler(request):
        calls.append(request)
        if case.startswith("sse-"):
            code = {
                "sse-denied": "CommodityNotPurchased",
                "sse-unknown": "UnknownError",
                "sse-rate": "Throttling.RateQuota",
            }[case]
            payload = json.dumps({"error": {"code": code, "message": "private"}})
            return httpx.Response(
                200, text="data: " + payload + "\n\n", headers={"content-type": "text/event-stream"}
            )
        if case == "partial":
            return httpx.Response(
                200,
                text=_sse("first")
                + 'data: {"error":{"code":"limit_requests","message":"private"}}\n\n',
                headers={"content-type": "text/event-stream"},
            )
        if case == "free":
            return _limited("insufficient_quota", "Free allocated quota exceeded.")
        if case == "long":
            return _limited("limit_requests", **{"Retry-After": "90"})
        return _limited(case)

    model = _model(monkeypatch, handler, "test-" + case)
    middleware = SafeModelFailoverMiddleware(
        health=ModelHealthRegistry(),
        candidates=lambda *_: [],
        model_for_ref=lambda ref: model,
        max_retries=2,
        initial_delay=0,
        max_delay=0,
        on_failure="error",
    )

    async def invoke(request):
        async for chunk in request.model.astream(request.messages):
            emitted.append(chunk.content)
        pytest.fail("an interrupted invocation must not look successful")

    with pytest.raises(CompanyCallStopped) as caught:
        await middleware.awrap_model_call(
            ModelRequest(model=model, messages=[HumanMessage(content="hello")]), invoke
        )
    assert len(calls) == expected
    snapshot = counters.snapshot()
    assert snapshot["company_model_stream_throttles_total"] == (
        expected if case in {"partial", "sse-rate"} else 0
    )
    assert snapshot["company_model_retries_total"] == expected - 1
    assert snapshot["company_model_recovered_total"] == 0
    assert snapshot["company_model_waiting"] == 0
    assert [r.headers["X-DashScope-Wait-Timeout"] for r in calls] == ["3"] + ["0"] * (expected - 1)
    assert emitted == (["first"] if case == "partial" else [])
    assert "private" not in str(caught.value) + caplog.text
    assert "test-" + case in caplog.text
    label = (
        "已停止"
        if case == "partial"
        else "管理员"
        if case in {"free", "BudgetLimitExceeded", "sse-denied"}
        else "限流"
    )
    if case == "sse-unknown":
        assert str(caught.value) == "company model service unavailable"
    else:
        assert label in format_stream_error(caught.value, "zh")


def test_pressure_is_scoped_and_staggers_waiters_without_extending_on_refusal(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(company_throttle, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    pressure = ModelPressure()
    pressure.defer("flash", 12)
    assert pressure.delay("plus", 8) == 0
    with pytest.raises(CompanyCallStopped):
        pressure.delay("flash", 8)
    clock[0] += 10
    assert pressure.delay("flash", 8) == 2
    assert pressure.delay("flash", 8) == pytest.approx(2.15)
    clock[0] += 3
    assert pressure.delay("flash", 8) == 0


@pytest.mark.parametrize(
    "code",
    [
        "insufficient_quota",
        "Throttling.AllocationQuota",
        "Throttling.BurstRate",
        "Throttling.ServiceOverloaded",
        "Throttling.Concurrency",
    ],
)
def test_short_retry_after_is_a_minimum_not_an_extra_wait(code):
    call = company_throttle.CompanyCall("flash", ModelPressure())
    exc = RuntimeError()
    exc.status_code = 429
    exc.body = {"code": code}
    exc.response = SimpleNamespace(headers={"retry-after": "4"})
    call.failed(exc)
    assert call.delay() == pytest.approx(4, abs=0.25)


@pytest.mark.parametrize("sync", [True, False])
async def test_waiter_obeys_extended_cooldown_and_not_other_waiters(monkeypatch, counters, sync):
    clock = [100.0]
    pressure = ModelPressure()
    waits = []

    def sleep(seconds):
        assert counters.snapshot()["company_model_waiting"] == 1
        waits.append(seconds)
        if len(waits) == 1:
            # Another in-flight request reports new pressure while we sleep.
            pressure.defer("flash", 3)
        else:
            # A later waiter reserves a slot behind us, not a fresh cooldown.
            assert len(waits) == 2
            assert pressure.delay("flash", 8) == pytest.approx(2.15)
        clock[0] += seconds

    async def asleep(seconds):
        sleep(seconds)

    monkeypatch.setattr(
        company_throttle, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep)
    )
    monkeypatch.setattr(company_throttle, "asyncio", SimpleNamespace(sleep=asleep))
    pressure.defer("flash", 1)
    call = company_throttle.CompanyCall("flash", pressure)
    if sync:
        call.wait()
    else:
        await call.await_slot()
    assert waits == [1, 2]
    assert counters.snapshot()["company_model_waiting"] == 0
    assert counters.snapshot()["company_model_queued_total"] == 1


async def test_budget_exhausted_while_queued_stops_without_a_retry(monkeypatch, counters):
    clock = [100.0]
    pressure = ModelPressure()

    async def sleep(seconds):
        clock[0] += seconds
        pressure.defer("flash", 6)

    monkeypatch.setattr(company_throttle, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(company_throttle, "asyncio", SimpleNamespace(sleep=sleep))
    pressure.defer("flash", 3)
    with pytest.raises(CompanyCallStopped, match="HTTP 429"):
        await company_throttle.CompanyCall("flash", pressure).await_slot()
    snapshot = counters.snapshot()
    assert snapshot["company_model_queue_rejected_total"] == 1
    assert snapshot["company_model_waiting"] == 0
    assert snapshot["company_model_retries_total"] == 0
    # Local queue refusal is not a second upstream rejection.
    assert snapshot["company_model_429_total"] == 0


async def test_cancelled_wait_releases_current_gauge(counters):
    pressure = ModelPressure()
    pressure.defer("flash", 4)
    waiter = asyncio.create_task(company_throttle.CompanyCall("flash", pressure).await_slot())
    await asyncio.sleep(0)
    assert counters.snapshot()["company_model_waiting"] == 1
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    assert counters.snapshot()["company_model_waiting"] == 0
    assert counters.snapshot()["company_model_retries_total"] == 0


def test_partial_stream_signal_throttles_siblings_but_never_replays(counters):
    pressure = ModelPressure()
    current = company_throttle.CompanyCall("flash", pressure)
    current.emitted = True
    err = RuntimeError()
    err.status_code = 429
    err.body = {"code": "limit_requests"}
    err.response = SimpleNamespace(headers={"retry-after": "3"})
    with pytest.raises(CompanyCallStopped, match="interrupted"):
        current.failed(err)
    assert current.retries == 0
    assert company_throttle.CompanyCall("flash", pressure).delay() == pytest.approx(3, abs=0.25)
    assert company_throttle.CompanyCall("plus", pressure).delay() == 0


def test_queue_capacity_is_bound_by_remaining_budget(monkeypatch, counters):
    monkeypatch.setattr(company_throttle, "time", SimpleNamespace(monotonic=lambda: 100.0))
    pressure = ModelPressure()
    pressure.defer("flash", 7.8)
    for delay in (7.8, 7.95):
        assert company_throttle.CompanyCall("flash", pressure).delay() == pytest.approx(delay)
    with pytest.raises(CompanyCallStopped, match="HTTP 429"):
        company_throttle.CompanyCall("flash", pressure).delay()
    assert counters.snapshot()["company_model_queue_rejected_total"] == 1
    assert counters.snapshot()["company_model_429_total"] == 0
