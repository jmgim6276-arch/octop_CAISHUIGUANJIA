"""R16 native workspace tickets, child actions and offline fallback. Synthetic only."""

import io
import json
import secrets
import time
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from octop.infra.taxdesk import cloud, embedded, runtime


def sample():
    return {
        "origin": "https://scm.example",
        "access_token": secrets.token_urlsafe(48),
        "account_id": "42",
        "expires_at": int(time.time()) + 240,
        "device_id": str(uuid4()),
        "info": {
            "status": "active",
            "scope": ["account:read", "payroll-mail"],
            "can_start_work": True,
            "account_id": "42",
        },
    }


def http(monkeypatch, handler):
    base = httpx.AsyncClient

    def create(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        return base(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(cloud.httpx, "AsyncClient", create)


def company(data, bindings):
    async def request(name, **kwargs):
        assert name == "tax-advisor"
        return {"state": "connected", "cloud": data}

    return SimpleNamespace(binding=lambda *_: {"remote_token": next(bindings)}, request=request)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fields", [("content_token",), ("feedback_token",), ("content_token", "feedback_token")]
)
async def test_extra_tickets_only_delivered_to_the_native_child(monkeypatch, fields):
    data = sample()
    tickets = {key: "w1." + secrets.token_urlsafe(64) for key in fields}

    def serve(request):
        assert str(request.url) == "https://scm.example/api/v2/sso/workspace"
        assert request.method == "POST" and request.content == b"{}"
        assert request.headers["authorization"] == "Bearer " + data["access_token"]
        return httpx.Response(200, json={**tickets, "expires_at": data["expires_at"]})

    http(monkeypatch, serve)
    state, grant = await cloud.connect(company(data, iter(["a"] * 3)), "ref", 5)
    assert state == "connected" and grant
    assert "workspace" not in grant.model_dump()
    assert all(v not in repr(grant) + grant.model_dump_json() for v in tickets.values())
    proc = SimpleNamespace(stdin=io.BytesIO(), poll=lambda: None)
    live = embedded._Surface(5, uuid4(), 1, proc)
    monkeypatch.setattr(embedded, "_surface", live)
    assert embedded.deliver(5, live.lease, grant)
    payload = json.loads(proc.stdin.getvalue())["cloud"]
    assert payload["workspace"] == {**tickets, "expires_at": data["expires_at"]}
    assert payload["info"]["scope"] == ["account:read", "payroll-mail"]
    monkeypatch.setattr(cloud.time, "time", lambda: data["expires_at"])
    assert "workspace" not in grant.native_payload()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "legacy",
        "bad",
        "too-long",
        "wrong-host",
        "overlong",
        "expired",
        "unexpected",
        "timeout",
        "duplicate",
        "payroll",
        "disabled",
        "empty",
    ],
)
async def test_unsupported_workspace_does_not_disable_payroll_or_local_tools(monkeypatch, case):
    data = sample()

    def serve(request):
        ticket = "s" * 73
        result = {"content_token": ticket, "expires_at": data["expires_at"]}
        if case == "legacy":
            return httpx.Response(404)
        if case == "disabled":
            return httpx.Response(403)
        if case == "timeout":
            raise httpx.ReadTimeout("offline")
        if case == "wrong-host":
            return httpx.Response(302, headers={"Location": "https://invalid.example"})
        if case == "too-long":
            return httpx.Response(200, content=b" " * 5000 + json.dumps(result).encode())
        if case == "bad":
            result["content_token"] = "bad"
        if case == "unexpected":
            result["url"] = "https://other.example"
        if case == "expired":
            result["expires_at"] = 1
        if case == "overlong":
            result["expires_at"] += 1
        if case == "empty":
            result.pop("content_token")
        if case == "duplicate":
            result["feedback_token"] = ticket
        if case == "payroll":
            result["content_token"] = data["access_token"]
        return httpx.Response(200, json=result)

    http(monkeypatch, serve)
    state, grant = await cloud.connect(company(data, iter(["a"] * 3)), "ref", 5)
    assert state == "connected" and grant
    assert "workspace" not in grant.native_payload()


@pytest.mark.asyncio
async def test_company_switch_while_fetching_workspace_revokes_the_lease(monkeypatch):
    data = sample()

    def serve(request):
        return httpx.Response(
            200, json={"content_token": "a" * 73, "expires_at": data["expires_at"]}
        )

    http(monkeypatch, serve)
    revoked = []
    monkeypatch.setattr(cloud.Grant, "revoke", lambda g: revoked.append(g.account_id))
    assert await cloud.connect(company(data, iter(["a", "a", "b"])), "ref", 1) == (
        "unavailable",
        None,
    )
    assert revoked == ["42"]


def mounted(monkeypatch, message):
    proc = SimpleNamespace(stdout=io.BytesIO(message), stdin=io.BytesIO(), poll=lambda: None)
    live = embedded._Surface(5, uuid4(), 1, proc)
    monkeypatch.setattr(embedded, "_surface", live)
    return live


def pulse(surface, sequence=2, uid=5, op="heartbeat"):
    return embedded.update(
        embedded.Host(1, 1),
        uid,
        "name",
        embedded.Frame(lease=surface.lease, sequence=sequence, op=op),
    )


@pytest.mark.parametrize("action", ["account", "updates", "refresh", "logout"])
def test_confirmed_host_action_consumed_once_on_same_lease(monkeypatch, action):
    live = mounted(monkeypatch, f"HOST_ACTION {action}\r\n".encode())
    embedded._receive(live, None, "")
    assert pulse(live, 1) is None
    with pytest.raises(runtime.AdvisorUnavailable):
        pulse(live, uid=17)
    assert pulse(live)["host_action"] == action
    assert "host_action" not in pulse(live, 3)


@pytest.mark.parametrize(
    "line",
    [
        b"HOST_ACTION account xyz\n",
        b"HOST_ACTION /admin\n",
        b"x" * 16448 + b"HOST_ACTION logout\n",
        b"HOST_ACTION updates",
        b"HOST_ACTION install\n",
    ],
)
def test_never_treat_untrusted_or_truncated_events_as_actions(monkeypatch, line):
    live = mounted(monkeypatch, line)
    embedded._receive(live, None, "")
    assert "host_action" not in pulse(live)


def test_hidden_or_stale_actions_are_not_sent(monkeypatch):
    live = mounted(monkeypatch, b"HOST_ACTION logout\n")
    embedded._receive(live, None, "")
    assert "host_action" not in pulse(live, op="hide")
    assert "host_action" not in pulse(live, 3)
    newer = mounted(monkeypatch, b"")
    live.process.stdout = io.BytesIO(b"HOST_ACTION updates\n")
    embedded._receive(live, None, "")
    assert "host_action" not in pulse(newer)
