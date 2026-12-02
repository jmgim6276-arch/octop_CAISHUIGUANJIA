from __future__ import annotations

import json
import runpy
from pathlib import Path
from typing import Any

import httpx
import pytest


@pytest.fixture
def probe() -> dict[str, Any]:
    return runpy.run_path(
        str(
            Path(__file__).resolve().parents[2] / "scripts/windows/verify_company_model_delivery.py"
        )
    )


async def test_probe_reassembles_stream_tools_and_keeps_secrets_out_of_report(
    probe: dict[str, Any],
) -> None:
    chunks = [
        {"choices": [{"delta": {"reasoning_content": "test-only reasoning"}}]},
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call-1",
                                "function": {"name": "echo_probe", "arguments": '{"value":'},
                            }
                        ]
                    }
                }
            ]
        },
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "7}"}}]}}]},
        {
            "id": "response-1",
            "choices": [],
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 4,
                "total_tokens": 14,
                "unexpected_secret": "sk-mother",
            },
        },
    ]
    body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
    seen = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=body, headers={"x-request-id": "request-1"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        record, message = await probe["request_sample"](
            client,
            "https://test.cn-beijing.maas.aliyuncs.com",
            "st-private",
            "candidate",
            [{"role": "user", "content": "test"}],
            stream=True,
            tools=True,
        )
    assert record["ok"] is True
    assert record["usage"]["total_tokens"] == 14
    assert record["request_id"] == "request-1"
    assert message["tool_calls"][0]["function"]["arguments"] == '{"value":7}'
    assert message["reasoning_content"] == "test-only reasoning"
    assert seen[0].headers["Authorization"] == "Bearer st-private"
    for private in ("sk-mother", "st-private", "test-only reasoning"):
        assert private not in json.dumps(record)


async def test_truncated_stream_is_not_success(probe: dict[str, Any]) -> None:
    body = 'data: {"choices":[{"delta":{"content":"OK"}}]}\n\n'
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text=body))
    ) as client:
        record, _ = await probe["request_sample"](
            client,
            "https://test.cn-beijing.maas.aliyuncs.com",
            "st-private",
            "candidate",
            [],
            stream=True,
        )
    assert record["ok"] is False


async def test_upstream_error_body_is_not_copied_to_report(probe: dict[str, Any]) -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                403, text="sk-sensitive", headers={"x-request-id": "st-secret"}
            )
        )
    ) as client:
        record, _ = await probe["request_sample"](
            client,
            "https://test.cn-beijing.maas.aliyuncs.com",
            "st-private",
            "candidate",
            [],
        )
    assert record["ok"] is False
    assert record["http_status"] == 403
    assert record["request_id"] is None
    assert "sk-sensitive" not in json.dumps(record)


def test_usage_counts_subsets_only_once(probe: dict[str, Any]) -> None:
    assert probe["usage_summary"](
        {
            "prompt_tokens": 10,
            "completion_tokens": 4,
            "total_tokens": 14,
            "cached_tokens": 6,
            "reasoning_tokens": 2,
        }
    ) == {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14}
    assert probe["usage_summary"]({"total_tokens": True, "prompt_tokens": -1}) == {}


@pytest.mark.parametrize("value", ["", "sk-secret", "st-secret", "bad\nvalue", None])
def test_report_identifiers_reject_credential_shaped_values(
    probe: dict[str, Any],
    value: object,
) -> None:
    assert probe["safe_identifier"](value) is None


def test_late_failure_preserves_completed_samples(
    probe: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from octop.infra.company_accounts.model_tokens import TokenIssueError

    main = probe["main"]
    scope = main.__globals__
    monkeypatch.setitem(scope, "ROOT", tmp_path)
    monkeypatch.setattr(scope["sys"].stdin, "isatty", lambda: True)
    answers = iter(["workspace-1", "8852718"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(scope["getpass"], "getpass", lambda _: "sk-test-private")

    async def fail_late(*args: Any, **kwargs: Any) -> None:
        if "report" in kwargs:
            kwargs["report"]["real_calls"] = [{"case": "normal", "ok": True}]
        raise TokenIssueError("unsafe temporary credential expiry")

    monkeypatch.setitem(scope, "verify", fail_late)
    previous_disable = scope["logging"].root.manager.disable
    previous_filters = list(scope["warnings"].filters)
    assert main() == 1
    assert scope["logging"].root.manager.disable == previous_disable
    assert scope["warnings"].filters == previous_filters
    reports = list(tmp_path.rglob("probe-*.json"))
    assert len(reports) == 1
    data = json.loads(reports[0].read_text(encoding="utf-8"))
    assert data["real_calls"] == [{"case": "normal", "ok": True}]
    assert data["api_probe_passed"] is False
    assert "sk-test-private" not in reports[0].read_text(encoding="utf-8")


async def test_expiry_only_requests_sixty_seconds_without_repeating_model_suite(
    probe: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from octop.infra.company_accounts.model_tokens import TemporaryCredential

    verify = probe["verify"]
    scope = verify.__globals__
    issued = []
    calls = []
    waited = []

    async def issue(*args: Any, **kwargs: Any) -> TemporaryCredential:
        issued.append(kwargs)
        assert kwargs["ttl_seconds"] == 60
        assert kwargs["entitlement_expires_at"] - scope["time"].time() > 110
        return TemporaryCredential("st-private", int(scope["time"].time()) + 60)

    async def sample(*args: Any, **kwargs: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        calls.append(args)
        return (
            {
                "http_status": 200 if len(calls) == 1 else 401,
                "ok": len(calls) == 1,
                "usage": {"total_tokens": 2},
            },
            {},
        )

    async def sleep(seconds: float) -> None:
        waited.append(seconds)

    monkeypatch.setitem(scope, "issue_temporary_credential", issue)
    monkeypatch.setitem(scope, "request_sample", sample)
    monkeypatch.setattr(scope["asyncio"], "sleep", sleep)
    report = await verify("workspace-1", "sk-private", "8852718", expiry_only=True)
    assert len(issued) == 1
    assert len(calls) == 2
    assert 60 < waited[0] <= 62
    assert report["scope"] == "expiry_only"
    assert report["api_probe_passed"] is True
    assert report["production_ready"] is False
    assert "private" not in json.dumps(report)
