"""Only fictional operator credentials are used, all provider calls are intercepted."""

import json
from types import SimpleNamespace

import httpx
import pytest

from octop.infra.company_accounts.model_quotas import lookup_quota

MODEL = "qwen3.8-max"
SECRET = "sk-fiction-quota-credential"
LIMIT = {
    "request_limit": 500,
    "request_limit_period": 1,
    "usage_limit": 500000,
    "usage_limit_period": 6,
    "usage_limit_field": "total_tokens",
    "async_user_queue_limit": None,
    "async_user_concurrency_limit": None,
}
ROW = {
    "model": MODEL,
    "workspace_id": "ws-fiction",
    "model_limit": LIMIT,
    "workspace_limit": None,
}


@pytest.fixture
def settings(tmp_path, monkeypatch):
    path = tmp_path / "lookup.json"
    path.write_text(json.dumps({"workspace": "ws-fiction", "api_key": SECRET}), encoding="utf-8")
    monkeypatch.setenv("KXCZ_BAILIAN_QUOTA_FILE", str(path))
    return path


async def query(handler):
    svc = SimpleNamespace(
        accounts=SimpleNamespace(require_operator=lambda actor: None),
        catalog=lambda: SimpleNamespace(models=[SimpleNamespace(id=MODEL)]),
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), follow_redirects=True
    ) as client:
        result = await lookup_quota(svc, object(), MODEL, client=client)
    assert SECRET not in result.model_dump_json()
    return result


@pytest.mark.parametrize(
    "row",
    [
        ROW,
        {
            **ROW,
            "model_limit": None,
            "workspace_limit": {
                **LIMIT,
                "request_limit": 0,
                "request_limit_period": 60,
                "usage_limit": None,
                "usage_limit_period": None,
                "usage_limit_field": None,
                "async_user_queue_limit": 10,
                "async_user_concurrency_limit": 2,
            },
        },
    ],
)
async def test_lookup_keeps_original_periods_and_null_scopes(settings, row):
    def handler(request):
        assert request.method == "GET"
        assert str(request.url) == (
            f"https://ws-fiction.cn-beijing.maas.aliyuncs.com/api/v1/models/limits?model={MODEL}"
        )
        assert request.headers["Authorization"] == f"Bearer {SECRET}"
        return httpx.Response(
            200, json={"success": True, "output": {"quotas": [{**row, "untrusted": SECRET}]}}
        )

    result = await query(handler)
    assert result.status == "ok"
    assert result.checked_at > 0
    assert result.snapshot.model_dump() == row


@pytest.mark.parametrize(
    ("status", "payload", "expected"),
    [
        (200, {"success": True, "output": {"quotas": []}}, "empty"),
        (200, {"success": False}, "unavailable"),
        (200, {"success": True, "output": {}}, "unavailable"),
        (401, {}, "denied"),
        (403, {}, "denied"),
        (429, {}, "throttled"),
        (500, {}, "unavailable"),
        (302, {}, "unavailable"),
    ],
)
async def test_lookup_sanitizes_failures_without_retry_or_redirect(
    settings, status, payload, expected
):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            status,
            json={**payload, "message": SECRET},
            headers={"Location": "https://invalid.test"},
        )

    result = await query(handler)
    assert len(requests) == 1
    assert result.status == expected
    assert result.snapshot is None


@pytest.mark.parametrize(
    "diff",
    [
        {"workspace_id": "other"},
        {"model": "other"},
        {"model_limit": {**LIMIT, "usage_limit_period": None}},
        {"model_limit": {**LIMIT, "usage_limit_field": SECRET}},
        {"model_limit": {**LIMIT, "request_limit": True}},
        {"model_limit": {}},
    ],
)
async def test_lookup_rejects_mismatched_or_incomplete_limits(settings, diff):
    result = await query(
        lambda _: httpx.Response(
            200, json={"success": True, "output": {"quotas": [{**ROW, **diff}]}}
        )
    )
    assert result.status == "unavailable"


async def test_lookup_network_error_and_bad_server_configuration(settings):
    def timeout(_):
        raise httpx.ReadTimeout(SECRET)

    assert (await query(timeout)).status == "unavailable"
    for value in (
        {"workspace": "ws-fiction.invalid/", "api_key": SECRET},
        {"workspace": "ws-fiction", "api_key": SECRET + "\n"},
        {"workspace": SECRET, "api_key": SECRET},
    ):
        settings.write_text(json.dumps(value), encoding="utf-8")
        result = await query(lambda _: pytest.fail("invalid configuration must not reach provider"))
        assert result.status == "invalid_config"
