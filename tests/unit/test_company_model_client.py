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
from octop.infra.agents.middleware.model_failover import SafeModelFailoverMiddleware
from octop.infra.agents.providers.company_runtime import (
    CompanyChatModelFactory,
    CompanyCredentialResolver,
    CompanyHarnessManager,
    credential_model,
)
from octop.infra.agents.providers.health import ModelHealthRegistry
from octop.infra.company_accounts.client import CompanyClient
from octop.infra.company_accounts.membership import CompanyMembership
from octop.infra.company_accounts.model_client import COMPANY_CREDENTIAL_MARKER, COMPANY_PROVIDER
from octop.infra.company_accounts.model_tokens import TemporaryCredential
from octop.infra.company_accounts.models import CompanyCatalog, CompanyModels
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.errors import OctopError
from octop.infra.users.manager import UserManager
from octop.infra.users.permissions import user_has_permission
from octop.infra.utils.paths import PathLayout
from tests.unit.test_company_accounts import app_for, authority, provision  # noqa: F401


async def test_runtime_clients_share_activity_count_and_cleanup_on_failure(connected_models):
    remote, models, _ = connected_models
    user, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    second = CompanyClient(remote.services, transport=remote.transport)
    remote_user = models.accounts.users.get("fiction-owner")
    repo = models.services.repos.company_membership_repo

    def active():
        return repo.task_status(remote_user.id, now=int(time.time()))["online_tasks"]

    async with remote.track_task(user.id):
        assert active() == 1
        with pytest.raises(RuntimeError):
            async with second.track_task(user.id):
                assert active() == 2
                raise RuntimeError("simulated invocation failure")
        assert active() == 1
    assert active() == 0


async def test_idle_monitor_preserves_live_task_count_and_stops_after_logout(connected_models):
    remote, models, _ = connected_models
    user, ref = await remote.login("fiction-owner", "FictionalSecure617!")
    remote_user = models.accounts.users.get("fiction-owner")
    repo = models.services.repos.company_membership_repo
    await remote.report_online_devices()
    assert repo.task_status(remote_user.id, now=int(time.time())) == {
        "online_tasks": 0,
        "unknown_devices": 0,
    }
    async with remote.track_task(user.id):
        await remote.report_online_devices()
        assert repo.task_status(remote_user.id, now=int(time.time()))["online_tasks"] == 1
    remote.start_activity_monitor()
    first = remote._activity_monitor
    remote.start_activity_monitor()
    assert remote._activity_monitor is first
    await remote.stop_activity_monitor()
    assert first.done()
    assert remote._activity_monitor is None
    await remote.logout(ref, user.id)
    assert remote.services.settings_repo.get("company:active:" + str(user.id)) is None
    await remote.report_online_devices()
    assert repo.task_status(remote_user.id, now=int(time.time())) == {
        "online_tasks": 0,
        "unknown_devices": 0,
    }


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


@pytest.mark.parametrize(
    "authority_url", ["https://company.example", "https://company.example/v2", "http://127.0.0.1"]
)
async def test_invitation_link_targets_pinned_https_authority(connected_models, authority_url):
    remote, _, _ = connected_models
    remote.url = authority_url
    if authority_url.endswith("/v2"):
        remote.transport.root_path = "/v2"
    user, ref = await remote.login("fiction-owner", "FictionalSecure617!")
    result = await remote.manage_membership(
        ref, user.id, {"action": "invite", "phone": "13800000005"}
    )
    if authority_url.startswith("https:"):
        assert (
            result["invitation_url"]
            == authority_url.removesuffix("/v2") + "/company-invite#token=" + result["token"]
        )
        assert "?token=" not in result["invitation_url"]
    else:
        assert result["invitation_url"] is None


async def test_company_role_changes_preserve_identity_without_local_admin_access(connected_models):
    from octop.api.common.agent import assert_agent_access_row, assert_agent_owner

    remote, models, _ = connected_models
    owner, original_ref = await remote.login("fiction-owner", "FictionalSecure617!")
    member, _ = await remote.login("fiction-member", "FictionalSecure617!")
    assert not owner.is_admin and not member.is_admin
    assert user_has_permission(owner, "users") and not user_has_permission(member, "users")
    assert not user_has_permission(owner, "backup")
    private_agent = SimpleNamespace(user_id=member.id, is_shared=0)
    for check in (assert_agent_access_row, assert_agent_owner):
        with pytest.raises(OctopError):
            check(private_agent, owner)
        check(private_agent, member)
    preferences = '{"personal-marker":"preserve-me"}'
    remote.services.user_repo.set_preferences_json(owner.id, preferences)
    # Simulate the local superuser mapping shipped before this change.
    await remote.users.set_role(owner.username, "admin")
    assert owner.is_admin
    recovered, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    assert recovered.id == owner.id and not recovered.is_admin
    authority_owner = models.accounts.users.get("fiction-owner")
    authority_member = models.accounts.users.get("fiction-member")
    membership = CompanyMembership(models.accounts)
    handoff = membership.request_ownership(authority_owner, authority_member.id)
    membership.accept_ownership(authority_member, handoff["transfer_id"])
    with pytest.raises(OctopError):
        await remote.verify(original_ref, owner.id, force=True)
    demoted, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    promoted, _ = await remote.login("fiction-member", "FictionalSecure617!")
    assert demoted.id == owner.id and promoted.id == member.id
    assert not demoted.is_admin and not promoted.is_admin
    assert not user_has_permission(demoted, "users")
    assert user_has_permission(promoted, "users")
    assert remote.services.user_repo.get(owner.id).preferences_json == preferences
    membership.set_role(authority_member, authority_owner.id, "admin")
    manager, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    assert not manager.is_admin and user_has_permission(manager, "users")
    assert not user_has_permission(manager, "backup")
    with pytest.raises(OctopError):
        assert_agent_access_row(private_agent, manager)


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


async def test_membership_switch_preserves_local_private_data_and_personal_model(
    connected_models, tmp_path
):
    from octop.infra.company_accounts.phone_verification import PhoneVerification
    from octop.infra.db.repos.customers import CustomerRepo

    remote, models, _ = connected_models
    accounts = models.accounts
    await accounts.register(username="personal-switch", password="FictionalSecure617!")
    authority_user = accounts.users.get("personal-switch")
    phone = "13800000009"
    phone_hash = PhoneVerification(accounts.services).phone_hash(phone)
    with accounts.services.db.transaction() as connection:
        connection.execute(
            "UPDATE company_user_origins SET verified_phone_hash=? WHERE user_id=?",
            (phone_hash, authority_user.id),
        )
    user, original_ref = await remote.login("personal-switch", "FictionalSecure617!")
    services = remote.services
    preferences = '{"personal-marker":"keep-through-transfer"}'
    services.user_repo.set_preferences_json(user.id, preferences)
    workspace = tmp_path / "private-business"
    workspace.mkdir()
    document = workspace / "业务资料.txt"
    document.write_text("personal business content", encoding="utf-8")
    services.agent_repo.create(
        agent_id="private-switch-expert",
        user_id=user.id,
        name="Private expert",
        config_json=json.dumps({"workspace_dir": str(workspace)}),
    )
    services.thread_repo.insert(
        thread_id="private-switch-thread",
        agent_id="private-switch-expert",
        user_id=user.id,
        channel_type="dashboard",
        session_key="private-switch",
    )
    services.provider_repo.create(
        name="personal-switch-provider",
        kind="openai",
        base_url="https://personal.invalid/v1",
        api_key="fictional-personal-secret",
    )
    services.settings_repo.set_active_model("personal-switch-provider", "chosen")
    business = CustomerRepo(services.db)
    business_customer = business.create("customers", user.id, {"name": "本人业务客户"})
    target, target_ref = await remote.login("fiction-owner", "FictionalSecure617!")
    invitation = await remote.manage_membership(
        target_ref, target.id, {"action": "invite", "phone": phone}
    )
    await remote.manage_membership(
        original_ref, user.id, {"action": "accept", "token": invitation["token"]}
    )
    changed = await remote.manage_membership(
        original_ref,
        user.id,
        {
            "action": "transfer",
            "token": invitation["token"],
            "archive_confirmed": True,
            "offline_confirmed": True,
        },
    )
    assert changed["state"] == "completed"

    for exit_again in (True, False):
        current, ref = await remote.login("personal-switch", "FictionalSecure617!")
        assert current.id == user.id
        assert services.user_repo.get(user.id).preferences_json == preferences
        assert services.agent_repo.get("private-switch-expert").user_id == user.id
        assert services.thread_repo.get("private-switch-thread").user_id == user.id
        assert document.read_text(encoding="utf-8") == "personal business content"
        assert (
            business.get("customers", current.id, business_customer["id"])["name"] == "本人业务客户"
        )
        assert business.get("customers", target.id, business_customer["id"]) is None
        assert services.settings_repo.get_active_model() == ("personal-switch-provider", "chosen")
        assert (
            services.provider_repo.get_by_name("personal-switch-provider").api_key
            == "fictional-personal-secret"
        )
        if exit_again:
            state = await remote.manage_membership(ref, current.id, {"action": "state"})
            result = await remote.manage_membership(
                ref,
                current.id,
                {
                    "action": "exit",
                    "change_id": "qa-local-preservation-exit",
                    "expected_version": state["membership_version"],
                    "offline_confirmed": True,
                },
            )
            assert result["state"] == "completed"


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
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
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
            final = {
                **chunk,
                "choices": [],
                "usage": {"prompt_tokens": 1, "completion_tokens": 3, "total_tokens": 4},
            }
            return httpx.Response(
                200,
                text="data: "
                + json.dumps(chunk)
                + "\n\ndata: "
                + json.dumps(final)
                + "\n\ndata: [DONE]\n\n",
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
    from octop.infra.db.repos.company_usage import CompanyUsageRepo

    ledger = CompanyUsageRepo(models.services.db)
    company = models.repo.key("one")["account_id"]
    assert ledger.summary(company)["tokens"] == 0
    await remote.flush_usage()
    await remote.flush_usage()
    assert ledger.summary(company)["tokens"] == (4 if streaming else 2)
    assert ledger.summary(company)["details"][0]["username"] == "fiction-owner"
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

    # Older authorities and credential adapters do not provide an upload receipt.
    async def legacy_credential(_user_id):
        return SimpleNamespace(
            api_key=cached.api_key, base_url=cached.base_url, catalog=cached.catalog
        )

    monkeypatch.setattr(remote.models, "credential", legacy_credential)
    await remote.flush_usage()
    tokens_before = ledger.summary(company)["tokens"]
    assert await invoke() == "OK"
    await remote.flush_usage()
    assert ledger.summary(company)["tokens"] == tokens_before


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
        # Delegated reads do not run the main expert's binary read guard.
        # Check the actual provider payload after the native filesystem filter.
        from deepagents.middleware.filesystem import _scrub_unsupported_multimodal_content
        from langchain_core.messages import ToolMessage

        source = ToolMessage(
            content=[{"type": "file", "mime_type": "application/pdf", "base64": "JVBERi0xLjQ="}],
            name="read_file",
            tool_call_id="pdf",
        )
        for chat in (company, factory.get_chat_model("personal/private")):
            cleaned = _scrub_unsupported_multimodal_content([source], chat)
            payload = chat._get_request_payload(cleaned)
            assert "JVBERi0xLjQ=" not in str(payload)
            assert "not attached" in str(payload)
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
    retry = SafeModelFailoverMiddleware(
        health=ModelHealthRegistry(),
        candidates=lambda *_: [],
        model_for_ref=manager.shared_factory.get_chat_model,
        max_retries=0,
        initial_delay=0,
        max_delay=0,
    )
    config = HarnessAgentConfig(
        workspace_dir=tmp_path / "company-agent",
        default_model=COMPANY_PROVIDER + "/one",
        middleware=[retry],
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
        scoped_retry = next(
            item
            for item in entry.config.middleware
            if isinstance(item, SafeModelFailoverMiddleware)
        )
        assert scoped_retry._model_for_ref.__self__ is factory
        assert retry._model_for_ref.__self__ is manager.shared_factory
        assert not issued  # constructing the graph never spends tokens
    finally:
        await manager.aclose()


def _publish_chat_catalog(models, version, default, ids, *, disabled=(), image_only=()):
    catalog = CompanyCatalog(
        version=version,
        default_model=default,
        models=[
            {
                "id": name,
                "name": name,
                "enabled": name not in disabled,
                "input": ["image"] if name in image_only else ["text"],
            }
            for name in ids
        ],
    )
    models.repo.publish(version, catalog.model_dump_json(), validated_at=int(time.time()))


async def test_image_only_catalog_does_not_replace_last_text_default(connected_models):
    remote, models, _ = connected_models
    owner, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    settings = remote.services.settings_repo
    previous = settings.get_active_model()
    provider = remote.services.provider_repo.get_by_name(COMPANY_PROVIDER)
    _publish_chat_catalog(
        models,
        "image-only",
        "qwen4-max",
        ["qwen4-max", "qwen3.7-plus"],
        disabled=["qwen3.7-plus"],
        image_only=["qwen4-max"],
    )
    with pytest.raises(OctopError) as exc:
        await remote.models.bootstrap(owner.id)
    from octop.infra.errors import ErrorCode

    assert exc.value.code == ErrorCode.COMPANY_MODEL_UNAVAILABLE
    assert settings.get_active_model() == previous
    assert (
        remote.services.provider_repo.get_by_name(COMPANY_PROVIDER).models_json
        == provider.models_json
    )


async def test_company_auto_orders_flagships_before_plus_and_respects_same_tier_default(
    connected_models,
):
    remote, models, _ = connected_models
    flash = "qwen3.8-flash"
    plus = "qwen3.7-plus"
    flagships = ["qwen4-max", "qwen3.8-max", "qwen3.7-max", "qwen3-max"]
    ids = [flash, "qwen3.6-plus", *reversed(flagships), plus]
    _publish_chat_catalog(models, "v2", flash, ids)
    owner, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    settings = remote.services.settings_repo

    def order():
        row = remote.services.provider_repo.get_by_name(COMPANY_PROVIDER)
        return [model["id"] for model in row.get_models()]

    assert settings.get_active_model() == (COMPANY_PROVIDER, "qwen4-max")
    assert order() == [*flagships, plus, "qwen3.6-plus", flash]

    _publish_chat_catalog(models, "v3", "qwen3.7-max", ids)
    await remote.models.bootstrap(owner.id)
    assert settings.get_active_model() == (COMPANY_PROVIDER, "qwen3.7-max")
    assert order()[:4] == ["qwen3.7-max", "qwen4-max", "qwen3.8-max", "qwen3-max"]

    _publish_chat_catalog(models, "v4", "qwen3.6-plus", ids)
    await remote.models.bootstrap(owner.id)
    assert settings.get_active_model() == (COMPANY_PROVIDER, "qwen4-max")
    assert order() == [*flagships, "qwen3.6-plus", plus, flash]


async def test_company_auto_skips_disabled_and_image_only_models_when_promoting_plus(
    connected_models,
):
    remote, models, _ = connected_models
    ids = ["qwen3.8-flash", "qwen3.6-plus", "qwen3.8-max", "qwen4-max", "qwen3.7-plus"]
    _publish_chat_catalog(
        models, "v2", ids[0], ids, disabled=["qwen4-max"], image_only=["qwen3.8-max"]
    )
    owner, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    settings = remote.services.settings_repo
    assert settings.get_active_model() == (COMPANY_PROVIDER, "qwen3.7-plus")
    row = remote.services.provider_repo.get_by_name(COMPANY_PROVIDER)
    assert row.get_models()[0]["id"] == "qwen3.7-plus"

    _publish_chat_catalog(
        models, "v3", "qwen3.6-plus", ["qwen3.8-flash", "qwen3.7-plus", "qwen3.6-plus"]
    )
    await remote.models.bootstrap(owner.id)
    assert settings.get_active_model() == (COMPANY_PROVIDER, "qwen3.6-plus")


@pytest.mark.parametrize("pin", [None, COMPANY_PROVIDER, "personal"])
async def test_company_catalog_upgrade_migrates_only_automatic_flash(connected_models, pin):
    remote, models, _ = connected_models
    flash = "qwen3.8-flash"
    _publish_chat_catalog(models, "v2", flash, [flash])
    owner, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    settings = remote.services.settings_repo
    assert settings.get_active_model() == (COMPANY_PROVIDER, flash)
    assert settings.get("active_model_automatic") == "1"
    if pin:
        settings.set_active_model(pin, flash)

    _publish_chat_catalog(models, "v3", flash, [flash, "qwen3.7-plus", "qwen3.8-max"])
    assert await remote.models.refresh(owner.id)
    expected = (pin, flash) if pin else (COMPANY_PROVIDER, "qwen3.8-max")
    assert settings.get_active_model() == expected
    assert settings.get("active_model_automatic") == ("0" if pin else "1")
    row = remote.services.provider_repo.get_by_name(COMPANY_PROVIDER)
    assert [model["id"] for model in row.get_models()] == ["qwen3.8-max", "qwen3.7-plus", flash]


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


@pytest.mark.parametrize(
    "failure,attempts", [(httpx.ReadTimeout, 2), (httpx.ConnectError, 2), (ValueError, 1)]
)
async def test_activity_recovers_only_from_transient_transport_errors(
    connected_models, monkeypatch, failure, attempts
):
    from octop.infra.errors import ErrorCode

    remote, _, _ = connected_models
    user, _ = await remote.login("fiction-owner", "FictionalSecure617!")
    original = remote.request
    seen = []

    async def simulate(path, **kwargs):
        if path == "activity":
            seen.append(kwargs["body"])
            if len(seen) == 1:
                raise OctopError(ErrorCode.COMPANY_AUTH_UNAVAILABLE, "unavailable") from failure(
                    "test"
                )
        return await original(path, **kwargs)

    monkeypatch.setattr(remote, "request", simulate)
    if attempts == 1:
        with pytest.raises(OctopError):
            await remote._report_activity(user.id, 1, require_full=True)
    else:
        await remote._report_activity(user.id, 1, require_full=True)
        assert seen[0] == seen[1]
    assert len(seen) == attempts
