from __future__ import annotations

import json

import httpx
import pytest

from octop.infra.company_accounts.model_tokens import (
    TemporaryCredential,
    TokenIssueError,
    issue_temporary_credential,
    workspace_origin,
)


async def test_shortens_ttl_and_never_returns_mother_key() -> None:
    seen = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"token": "st-test", "expires_at": 1025})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        result = await issue_temporary_credential(
            client,
            workspace="workspace-1",
            mother_key="secret-mother",
            entitlement_expires_at=1030,
            clock=lambda: 1000,
        )
    assert seen[0].url.params["expire_in_seconds"] == "25"
    assert seen[0].headers["Authorization"] == "Bearer secret-mother"
    assert seen[0].url.host == "workspace-1.cn-beijing.maas.aliyuncs.com"
    assert result.token == "st-test"
    assert "st-test" not in repr(result)
    assert "secret-mother" not in repr(result)


@pytest.mark.parametrize("deadline", [999, 1000, 1005, float("nan"), float("inf")])
async def test_invalid_entitlement_does_not_contact_upstream(deadline: float) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        pytest.fail("must not issue a credential")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(TokenIssueError):
            await issue_temporary_credential(
                client,
                workspace="test",
                mother_key="secret",
                entitlement_expires_at=deadline,
                clock=lambda: 1000,
            )


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"token": "secret-mother", "expires_at": 1010},
        {"token": "st-test", "expires_at": True},
        {"token": "st-test", "expires_at": 1000},
        {"token": "st-test", "expires_at": 2000},
        {"token": "st-test", "expires_at": 1010.5},
    ],
)
async def test_untrusted_responses_are_rejected_without_secret_leak(payload: object) -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=json.dumps(payload))
        )
    ) as client:
        with pytest.raises(TokenIssueError) as captured:
            await issue_temporary_credential(
                client,
                workspace="test",
                mother_key="secret-mother",
                entitlement_expires_at=1100,
                clock=lambda: 1000,
            )
    assert "secret-mother" not in str(captured.value)
    assert "st-test" not in str(captured.value)


async def test_redirect_cannot_forward_mother_key() -> None:
    seen = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(307, headers={"location": "https://another-host.invalid"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handle), follow_redirects=True
    ) as client:
        with pytest.raises(TokenIssueError, match="HTTP 307"):
            await issue_temporary_credential(
                client,
                workspace="test",
                mother_key="secret",
                entitlement_expires_at=1100,
                clock=lambda: 1000,
            )
    assert len(seen) == 1


@pytest.mark.parametrize("workspace", ["", "test/else", "x@evil", "x.evil", "a?b", "测试"])
def test_workspace_rejects_url_injection(workspace: str) -> None:
    with pytest.raises(ValueError):
        workspace_origin(workspace)


def test_region_is_allowlisted_and_credential_repr_redacted() -> None:
    with pytest.raises(ValueError):
        workspace_origin("test", "evil.example")
    assert "private" not in repr(TemporaryCredential("st-private", 1))


@pytest.mark.parametrize(
    "expiry,deadline,reason",
    [
        (999, 1060, "already expired"),
        (1061, 1060, "outlives entitlement"),
        (1060, 1100, "exceeds requested TTL"),
    ],
)
async def test_unsafe_expiry_has_numeric_diagnostics_but_still_rejects(
    expiry: int,
    deadline: int,
    reason: str,
) -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={"token": "st-private", "expires_at": expiry},
                headers={"date": "Thu, 01 Jan 1970 00:16:40 GMT"},
            )
        )
    ) as client:
        with pytest.raises(TokenIssueError, match=reason) as captured:
            await issue_temporary_credential(
                client,
                workspace="test",
                mother_key="sk-private",
                entitlement_expires_at=deadline,
                ttl_seconds=30,
                clock=lambda: 1000,
            )
    assert captured.value.timing["requested_ttl_seconds"] == 30
    assert captured.value.timing["returned_expires_at"] == expiry
    assert captured.value.timing["server_minus_local_seconds"] == 0
    assert "private" not in str(captured.value) + repr(captured.value.timing)
