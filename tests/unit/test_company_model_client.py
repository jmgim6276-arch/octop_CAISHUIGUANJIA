from __future__ import annotations

import asyncio
import json
import time
from contextvars import ContextVar
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from octop_harness import HarnessAgentConfig, HarnessAgentManager
from octop_harness.config import ModelConfig, ProviderConfig
from octop_harness.llm.factory import ChatModelFactory
from openai import AsyncOpenAI, OpenAI

from octop.config import OctopConfig
from octop.infra.agents.providers.company_runtime import (
    CompanyChatModelFactory,
    CompanyCredentialResolver,
    CompanyHarnessManager,
    credential_model,
)
from octop.infra.company_accounts.model_client import COMPANY_CREDENTIAL_MARKER, COMPANY_PROVIDER
from octop.infra.company_accounts.model_tokens import TemporaryCredential
from octop.infra.company_accounts.models import CompanyCatalog, CompanyModels
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.errors import OctopError
from octop.infra.users.manager import UserManager
from octop.infra.utils.paths import PathLayout
from tests.unit.test_company_accounts import app_for, authority, provision  # noqa: F401


@pytest.fixture
async def connected_models(authority, tmp_path, monkeypatch):  # noqa: F811
    accounts, operator, server = authority
    customer = await provision(accounts, operator)
    await provision(accounts, operator, "fiction-member", customer["account_id"])
    await provision(accounts, operator, "other-owner")
    models = CompanyModels(accounts)
    for key in ("one", "two"):
        models.add_key(
            operator,
            key_id=key,
            workspace="ws-fiction",
            region="cn-beijing",
            description=key,
            api_key="sk-" + key,
        )
    catalog = CompanyCatalog(
        version="v1", default_model="one", models=[{"id": "one", "name": "One"}]
    )
    models.repo.publish("v1", catalog.model_dump_json(), validated_at=int(time.time()))
    issued = []

    async def issue(client, **kwargs):
        issued.append(kwargs["mother_key"])
        return TemporaryCredential("st-issued-" + kwargs["mother_key"], int(time.time()) + 60)

    monkeypatch.setattr("octop.infra.company_accounts.models.issue_temporary_credential", issue)
    paths = PathLayout(tmp_path / "client")
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = SharedServices(
        paths,
        OctopConfig(company_auth_mode="client", company_auth_url="http://127.0.0.1"),
        RepoBundle.from_pool(db),
    )
    remote = services.company_client
    remote.users = UserManager(services)
    remote.transport = httpx.ASGITransport(app_for(server))
    yield remote, models, issued
    db.close()


async def test_login_bootstraps_models_and_separates_member_credentials(connected_models):
    remote, models, issued = connected_models
    owner, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    member, _ = await remote.login("fiction-member", "FictionalSecure617!")
    other, _ = await remote.login("other-owner", "FictionalSecure617!")
    assert (
        remote.services.provider_repo.get_by_name(COMPANY_PROVIDER).api_key
        == COMPANY_CREDENTIAL_MARKER
    )
    first, duplicate = await asyncio.gather(
        remote.models.credential(owner.id), remote.models.credential(owner.id)
    )
    assert first == duplicate
    assert len(issued) == 1
    second = await remote.models.credential(member.id)
    third = await remote.models.credential(other.id)
    assert second.api_key == first.api_key  # same customer mother key in this fake issuer
    assert third.api_key != first.api_key
    with remote.services.db.connect() as c:
        persisted = repr([tuple(row) for row in c.execute("SELECT * FROM providers").fetchall()])
        persisted += repr([tuple(row) for row in c.execute("SELECT * FROM settings").fetchall()])
    assert "st-issued" not in persisted
    assert "sk-one" not in persisted
    ref, _ = remote.models._binding(owner.id)
    await remote.logout(ref, owner.id)
    with pytest.raises(OctopError):
        await remote.models.credential(owner.id)


async def test_bootstrap_preserves_personal_provider_and_active_model(connected_models):
    remote, models, issued = connected_models
    repo = remote.services.provider_repo
    repo.create(
        name="personal",
        kind="openai",
        base_url="https://personal.invalid/v1",
        api_key="personal-secret",
    )
    remote.services.settings_repo.set_active_model("personal", "chosen")
    user, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    assert remote.services.settings_repo.get_active_model() == ("personal", "chosen")
    assert repo.get_by_name("personal").api_key == "personal-secret"
    assert remote.services.settings_repo.get("company:model:status:" + str(user.id)) == "ready"


@pytest.mark.parametrize("synchronous", [False, True])
@pytest.mark.parametrize("streaming", [False, True])
async def test_runtime_sends_temporary_token_to_upstream_without_mutating_shared_model(
    connected_models, monkeypatch, synchronous, streaming
):
    remote, models, issued = connected_models
    owner, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    monkeypatch.setattr(
        "octop.infra.agents.providers.company_runtime.configurable_user_id", lambda: None
    )
    seen = []

    def handle(request):
        seen.append(request)
        if streaming:
            chunk = {
                "id": "chatcmpl-test",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "one",
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": "OK"},
                        "finish_reason": None,
                    }
                ],
            }
            return httpx.Response(
                200,
                text="data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n",
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 1,
                "model": "one",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "OK"},
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    def upstream(**kwargs):
        return AsyncOpenAI(
            **kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle))
        )

    monkeypatch.setattr("octop.infra.agents.providers.company_runtime.AsyncOpenAI", upstream)
    monkeypatch.setattr(
        "octop.infra.agents.providers.company_runtime.OpenAI",
        lambda **kwargs: OpenAI(
            **kwargs, http_client=httpx.Client(transport=httpx.MockTransport(handle))
        ),
    )
    original = ChatOpenAI(
        model="one",
        api_key=COMPANY_CREDENTIAL_MARKER,
        base_url="https://ws-fiction.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
    )
    model = credential_model(
        original, CompanyCredentialResolver(remote.services, asyncio.get_running_loop(), owner.id)
    )
    messages = [HumanMessage(content="ping")]

    async def invoke():
        if streaming:
            if synchronous:
                return await asyncio.to_thread(
                    lambda: "".join(chunk.content for chunk in model.stream(messages))
                )
            return "".join([chunk.content async for chunk in model.astream(messages)])
        response = (
            await asyncio.to_thread(model.invoke, messages)
            if synchronous
            else await model.ainvoke(messages)
        )
        return response.content

    assert await invoke() == "OK"
    assert seen[0].headers["Authorization"] == "Bearer st-issued-sk-one"
    assert original.openai_api_key.get_secret_value() == COMPANY_CREDENTIAL_MARKER
    assert seen[0].url.host == "ws-fiction.cn-beijing.maas.aliyuncs.com"
    ref, cached = remote.models.credentials[owner.id]
    remote.models.credentials[owner.id] = (
        ref,
        cached.model_copy(update={"expires_at": int(time.time()) + 5}),
    )
    assert await invoke() == "OK"
    assert len(issued) == 2
    assert model.openai_api_key.get_secret_value() == COMPANY_CREDENTIAL_MARKER


async def test_resolver_uses_acting_member_and_never_falls_back_after_logout(
    connected_models, monkeypatch
):
    remote, models, issued = connected_models
    owner, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    other, _ = await remote.login("other-owner", "FictionalSecure617!")
    acting = ContextVar("test_acting_member", default=None)
    monkeypatch.setattr(
        "octop.infra.agents.providers.company_runtime.configurable_user_id", acting.get
    )
    resolver = CompanyCredentialResolver(remote.services, asyncio.get_running_loop(), owner.id)

    async def resolve(user_id):
        token = acting.set(user_id)
        try:
            return await resolver.resolve(resolver.user_id(), "one")
        finally:
            acting.reset(token)

    first, second = await asyncio.gather(resolve(owner.id), resolve(other.id))
    assert first.api_key != second.api_key
    ref, _ = remote.models._binding(other.id)
    await remote.logout(ref, other.id)
    with pytest.raises(OctopError):
        await resolve(other.id)
    with pytest.raises(OctopError):
        CompanyCredentialResolver(remote.services, asyncio.get_running_loop(), None).user_id()
    with pytest.raises(OctopError, match="worker thread"):
        resolver.resolve_sync("one")


async def test_parallel_registration_keeps_agent_factories_and_owner_scopes_isolated(
    connected_models, monkeypatch
):
    remote, models, issued = connected_models
    provider = ProviderConfig(
        id=COMPANY_PROVIDER,
        base_url="https://ws-fiction.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
        api_key=COMPANY_CREDENTIAL_MARKER,
        models=[ModelConfig(id="one", name="One")],
    )
    manager = CompanyHarnessManager(
        services=remote.services, providers=[provider], file_logging=False
    )
    parent = manager.shared_factory

    def register(self, config, **kwargs):
        factory = self._shared_factory
        time.sleep(0.03)
        assert self._shared_factory is factory
        return SimpleNamespace(agent=SimpleNamespace(model_factory=factory))

    monkeypatch.setattr(HarnessAgentManager, "_register_agent", register)
    first, second = await asyncio.gather(
        *[
            asyncio.to_thread(
                manager._register_agent, None, metadata={"user_id": owner}, agent_id=str(owner)
            )
            for owner in (11, 22)
        ]
    )
    assert first.agent.model_factory.resolver.owner_id == 11
    assert second.agent.model_factory.resolver.owner_id == 22
    assert first.agent.model_factory is not second.agent.model_factory
    assert manager.shared_factory is parent
    assert first.agent._owns_model_factory
    await manager.aclose()


async def test_scoped_factory_keeps_personal_models_and_tracks_catalog_updates(connected_models):
    remote, models, issued = connected_models
    provider = ProviderConfig(
        id=COMPANY_PROVIDER,
        base_url="https://ws-fiction.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
        api_key=COMPANY_CREDENTIAL_MARKER,
        models=[ModelConfig(id="one", name="One")],
    )
    personal = ProviderConfig(
        id="personal",
        base_url="https://personal.invalid/v1",
        api_key="fiction-private",
        models=[ModelConfig(id="private", name="Private")],
    )
    parent = ChatModelFactory([provider, personal])
    factory = CompanyChatModelFactory(
        parent, CompanyCredentialResolver(remote.services, asyncio.get_running_loop(), None)
    )
    try:
        company = factory.get_chat_model(COMPANY_PROVIDER + "/one")
        assert type(company).__name__ == "CredentialModel"
        assert company._harness_supported_input == {"text"}
        assert type(factory.get_chat_model("personal/private")).__name__ != "CredentialModel"
        parent._providers[COMPANY_PROVIDER] = ProviderConfig(
            id=COMPANY_PROVIDER,
            base_url=provider.base_url,
            api_key=COMPANY_CREDENTIAL_MARKER,
            models=[ModelConfig(id="two", name="Two")],
        )
        with pytest.raises(ValueError, match="not found or disabled"):
            factory.get_chat_model(COMPANY_PROVIDER + "/one")
        assert factory.get_chat_model(COMPANY_PROVIDER + "/two").model_name == "two"
    finally:
        await factory.aclose()
        await parent.aclose()


async def test_real_harness_registration_wires_company_factory_before_graph_compilation(
    connected_models, tmp_path
):
    remote, models, issued = connected_models
    provider = ProviderConfig(
        id=COMPANY_PROVIDER,
        base_url="https://ws-fiction.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
        api_key=COMPANY_CREDENTIAL_MARKER,
        models=[ModelConfig(id="one", name="One")],
    )
    manager = CompanyHarnessManager(
        services=remote.services, providers=[provider], file_logging=False
    )
    config = HarnessAgentConfig(
        workspace_dir=tmp_path / "company-agent",
        default_model=COMPANY_PROVIDER + "/one",
        memory_enabled=False,
        team_enabled=False,
    )
    try:
        entry = await manager.acreate_agent(
            config, agent_id="company-runtime-test", metadata={"user_id": 17}, init_workspace=False
        )
        factory = entry.agent.model_factory
        assert isinstance(factory, CompanyChatModelFactory)
        assert factory.resolver.owner_id == 17
        assert entry.agent._memory_runtime._model_factory is factory
        assert (
            factory.get_chat_model(COMPANY_PROVIDER + "/one").openai_api_key.get_secret_value()
            == COMPANY_CREDENTIAL_MARKER
        )
        assert manager.shared_factory is factory.parent
        assert not issued  # constructing the graph never spends tokens
    finally:
        await manager.aclose()


async def test_catalog_refresh_tracks_automatic_default_but_preserves_explicit_choice(
    connected_models,
):
    remote, models, _ = connected_models
    owner, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    settings = remote.services.settings_repo
    await remote.models.credential(owner.id)
    assert owner.id in remote.models.credentials
    assert settings.get_active_model() == (COMPANY_PROVIDER, "one")
    catalog = CompanyCatalog(
        version="v2",
        default_model="two",
        models=[{"id": "one", "name": "One"}, {"id": "two", "name": "Two"}],
    )
    models.repo.publish("v2", catalog.model_dump_json(), validated_at=int(time.time()))
    assert await remote.models.refresh(owner.id)
    assert owner.id not in remote.models.credentials
    credential = await remote.models.credential(owner.id)
    assert credential.catalog.version == "v2"
    assert settings.get_active_model() == (COMPANY_PROVIDER, "two")
    assert not await remote.models.refresh(owner.id)
    # Explicitly selecting the same currently automatic model is still a user pin.
    settings.set_active_model(COMPANY_PROVIDER, "two")
    catalog = CompanyCatalog(
        version="v3",
        default_model="three",
        models=[{"id": "two", "name": "Two"}, {"id": "three", "name": "Three"}],
    )
    models.repo.publish("v3", catalog.model_dump_json(), validated_at=int(time.time()))
    remote.models.refreshed.clear()
    assert await remote.models.refresh(owner.id)
    assert settings.get_active_model() == (COMPANY_PROVIDER, "two")
    assert settings.get("active_model_automatic") == "0"


async def test_catalog_refresh_failure_preserves_personal_models(connected_models, monkeypatch):
    from octop.infra.errors import ErrorCode

    remote, models, _ = connected_models
    owner, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    settings = remote.services.settings_repo
    settings.set_active_model("personal", "my-choice")

    async def unavailable(*args, **kwargs):
        raise OctopError(ErrorCode.COMPANY_AUTH_UNAVAILABLE, "QA offline")

    monkeypatch.setattr(remote, "request", unavailable)
    assert not await remote.models.refresh(owner.id)
    assert settings.get_active_model() == ("personal", "my-choice")
    assert settings.get("company:model:status:" + str(owner.id)) == "COMPANY_AUTH_UNAVAILABLE"


async def test_inflight_catalog_refresh_cannot_attach_after_logout(connected_models, monkeypatch):
    remote, models, _ = connected_models
    owner, ref = await remote.login("fiction-owner", "FictionalSecure617!")
    original = remote.request

    async def logout_before_reply(path, **kwargs):
        response = await original(path, **kwargs)
        remote.services.secret_repo.rotate("company:binding:" + ref, b"{}")
        return response

    monkeypatch.setattr(remote, "request", logout_before_reply)
    with pytest.raises(OctopError):
        await remote.models.bootstrap(owner.id)


async def test_client_status_exposes_only_public_configuration(connected_models):
    from fastapi import Response

    from octop.api.routers.company_models import client_status

    remote, _, _ = connected_models
    owner, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    await remote.models.credential(owner.id)
    server = SimpleNamespace(services=remote.services, user_manager=remote.users, app_runtime=None)
    response = Response()
    payload = await client_status(response, actor=owner, server=server)
    assert payload["status"] == "ready"
    assert payload["configuration"]["catalog"]["version"] == "v1"
    assert payload["configuration"]["usage_scope"] == "local_device"
    assert response.headers["Cache-Control"] == "no-store"
    assert "api_key" not in json.dumps(payload)
    assert "st-issued" not in json.dumps(payload)
    assert "remote_token" not in json.dumps(payload)
