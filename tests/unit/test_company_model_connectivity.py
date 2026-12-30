import json
import time
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from pydantic import SecretStr

from octop.api.routers import providers
from octop.infra.company_accounts.connectivity import probe_company_model
from octop.infra.company_accounts.model_client import COMPANY_CREDENTIAL_MARKER, COMPANY_PROVIDER
from octop.infra.db.repos.company_usage import CompanyUsageRepo
from octop.infra.errors import OctopError
from tests.unit.test_company_model_client import authority, connected_models  # noqa: F401

USAGE = {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}
REPLY = {"choices": [{"message": {"role": "assistant", "content": "OK"}}], "usage": USAGE}


def access():
    credential = SimpleNamespace(
        usage_ticket=SecretStr("test-receipt"),
        api_key=SecretStr("st-fixture"),
        base_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
        catalog=SimpleNamespace(
            default_model="flash", models=[SimpleNamespace(id="flash", enabled=True)]
        ),
    )
    return SimpleNamespace(
        credential=AsyncMock(return_value=credential),
        client=SimpleNamespace(
            usage_queue=Mock(), track_task=Mock(side_effect=lambda _: nullcontext())
        ),
    )


@pytest.mark.parametrize(
    ("status", "payload", "ok"),
    [
        (200, REPLY, True),
        (200, {"choices": []}, False),
        (401, {"error": "secret-like text"}, False),
        (403, {}, False),
    ],
)
async def test_company_ping(status, payload, ok):
    models = access()

    def transport(request):
        assert request.headers["authorization"] == "Bearer st-fixture"
        assert (
            str(request.url)
            == "https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions"
        )
        assert json.loads(request.content)["model"] == "flash"
        return httpx.Response(status, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        result = await probe_company_model(models, 81, None, client)
    assert result["ok"] is ok and "secret-like" not in str(result)
    if status >= 400:
        assert str(status) in result["error"]
    models.credential.assert_awaited_once_with(81)


async def test_retired_model_not_contacted():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected upstream call"))
    ) as client:
        with pytest.raises(OctopError):
            await probe_company_model(access(), 81, "retired", client)


async def test_saved_provider_button_uses_actor_and_keeps_marker(monkeypatch):
    row = SimpleNamespace(
        name=COMPANY_PROVIDER,
        api_key=COMPANY_CREDENTIAL_MARKER,
        base_url="https://ignored.invalid",
        enabled=True,
    )
    models = access()
    server = SimpleNamespace(
        services=SimpleNamespace(
            provider_repo=Mock(get=Mock(return_value=row)),
            company_client=SimpleNamespace(models=models),
        )
    )
    probe = AsyncMock(return_value={"ok": True})
    monkeypatch.setattr(providers, "probe_company_model", probe)
    result = await providers.admin_test_provider(
        1, Mock(), providers.ProviderTestBody(model_id="flash"), SimpleNamespace(id=42), server
    )
    assert result["ok"] and probe.await_args.args[:3] == (models, 42, "flash")
    assert row.api_key == COMPANY_CREDENTIAL_MARKER


@pytest.mark.parametrize("kind", ["none", "expired", "redirect"])
async def test_probe_requires_recordable_usage_before_dispatch(kind):
    models = access()
    if kind == "none":
        models.credential.return_value.usage_ticket = None
    if kind == "expired":
        models.client.usage_queue.start.side_effect = ValueError("expired")
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected upstream call")),
        follow_redirects=kind == "redirect",
    ) as client:
        with pytest.raises(OctopError):
            await probe_company_model(models, 81, "flash", client)


@pytest.mark.parametrize(
    "usage",
    [
        None,
        {},
        {**USAGE, "prompt_tokens": True},
        {**USAGE, "total_tokens": 9},
        {**USAGE, "prompt_tokens": -1, "total_tokens": 1},
    ],
)
async def test_malformed_usage_never_finishes_or_discards(usage):
    models = access()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={**REPLY, "usage": usage}))
    ) as client:
        assert not (await probe_company_model(models, 81, None, client))["ok"]
    queue = models.client.usage_queue
    queue.start.assert_called_once()
    queue.finish.assert_not_called()
    queue.discard_rejected.assert_not_called()


@pytest.mark.parametrize(
    ("status", "extra", "discard"),
    [
        (429, {}, True),
        (429, {"usage": USAGE}, False),
        (429, {"choices": []}, False),
        (500, {}, False),
        (0, {}, False),
        (307, {}, False),
    ],
)
async def test_only_an_explicit_first_refusal_discards_one_placeholder(status, extra, discard):
    models = access()
    queue = models.client.usage_queue
    requests = []

    def transport(request):
        requests.append(request)
        queue.start.assert_called_once()
        if not status:
            raise httpx.ReadTimeout("untrusted detail")
        return httpx.Response(
            status,
            json={
                "error": {"code": "Throttling.RateQuota", "message": "untrusted detail"},
                **extra,
            },
            headers={"Location": "https://ignored.invalid/"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        result = await probe_company_model(models, 81, "flash", client)
    assert not result["ok"] and "untrusted detail" not in result["error"]
    assert len(requests) == 1
    queue.finish.assert_not_called()
    if discard:
        queue.discard_rejected.assert_called_once_with(queue.start.return_value)
    else:
        queue.discard_rejected.assert_not_called()


async def test_drafts_and_mismatched_providers_cannot_forward_marker(monkeypatch):
    probe = AsyncMock(side_effect=AssertionError("marker sent to a provider"))
    monkeypatch.setattr(providers, "probe_provider_row", probe)
    monkeypatch.setattr(providers, "fetch_openai_compatible_models", probe)
    draft = {"name": "personal", "kind": "openai", "api_key": COMPANY_CREDENTIAL_MARKER}
    result = await providers.admin_test_provider_draft(
        providers.ProviderTestDraftBody(model_id="flash", **draft), Mock()
    )
    assert not result["ok"]
    result = await providers.admin_fetch_provider_models(
        providers.ProviderFetchModelsBody(**draft), Mock()
    )
    assert not result["ok"]
    server = Mock()
    server.services.provider_repo.get.return_value = SimpleNamespace(**draft, enabled=True)
    with pytest.raises(OctopError):
        await providers.admin_test_provider(1, Mock(), None, SimpleNamespace(id=1), server)
    probe.assert_not_awaited()


@pytest.mark.parametrize("scenario", ["logged_out", "disabled", "mismatch", "embedding"])
async def test_invalid_saved_company_provider_never_dispatches(monkeypatch, scenario):
    probe = AsyncMock(side_effect=AssertionError("unexpected probe"))
    monkeypatch.setattr(providers, "probe_provider_row", probe)
    monkeypatch.setattr(providers, "probe_company_model", probe)
    server = Mock()
    if scenario == "logged_out":
        server.services.company_client = None
    server.services.provider_repo.get.return_value = SimpleNamespace(
        name=COMPANY_PROVIDER,
        api_key=None if scenario == "mismatch" else COMPANY_CREDENTIAL_MARKER,
        enabled=scenario != "disabled",
    )
    body = providers.ProviderTestBody(embedding=scenario == "embedding")
    with pytest.raises(OctopError):
        await providers.admin_test_provider(1, Mock(), body, SimpleNamespace(id=1), server)
    probe.assert_not_awaited()


async def test_probe_reaches_authority_once_and_missing_usage_remains_pending(connected_models):  # noqa: F811
    remote, models, _ = connected_models
    user, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    usage = CompanyUsageRepo(models.services.db)
    account = models.repo.key("one")["account_id"]
    answers = iter([REPLY, {"choices": [], "usage": USAGE}, {"choices": []}])

    def upstream(request):
        assert json.loads(request.content)["model"] == "one"
        assert "company-session-required" not in request.headers["authorization"]
        return httpx.Response(200, json=next(answers))

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        for ok in [True, False, False]:
            assert (await probe_company_model(remote.models, user.id, None, client))["ok"] is ok
    await remote.flush_usage()
    await remote.flush_usage()
    summary = usage.summary(account)
    assert summary["tokens"] == 14
    assert summary["pending"] == 1
    assert remote.usage_queue.take(int(time.time()) + 3600) is None
