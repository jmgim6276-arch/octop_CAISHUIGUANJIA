"""Company catalog to chat request, with a local authority and a synthetic upstream."""

import asyncio
import json
import time
from types import SimpleNamespace

import httpx
from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from openai import AsyncOpenAI

from octop.infra.agents.middleware.reasoning import CONFIG_KEY, ReasoningRequestMiddleware
from octop.infra.agents.middleware.turn_policy import TurnPolicyMiddleware, configure_turn
from octop.infra.agents.providers.company_runtime import CompanyCredentialResolver, credential_model
from octop.infra.agents.providers.resolved import list_resolved_models
from octop.infra.agents.providers.store import ProviderStore
from octop.infra.company_accounts.model_client import COMPANY_CREDENTIAL_MARKER, COMPANY_PROVIDER
from octop.infra.company_accounts.models import CompanyCatalog
from octop.infra.gateway.process.processor import GlobalProcessor
from tests.unit.test_company_accounts import authority  # noqa: F401
from tests.unit.test_company_model_client import connected_models  # noqa: F401


async def test_company_qwen_thinking_toggle_reaches_request_without_changing_auto(
    connected_models,  # noqa: F811
    monkeypatch,
) -> None:
    desktop, service, _ = connected_models
    user, _ = await desktop.login("fiction-owner", "FictionalSecure617!")
    aliases = ("qwen3.8-flash", "qwen3.7-plus")
    other = "qwen3.8-flash-custom"
    catalog = CompanyCatalog(
        version="v2",
        default_model=aliases[0],
        models=[{"id": key, "name": key} for key in (*aliases, other)],
    )
    service.repo.publish("v2", catalog.model_dump_json(), validated_at=int(time.time()))
    assert await desktop.models.bootstrap(user.id)
    assert not await desktop.models.bootstrap(user.id)
    repo = desktop.services.provider_repo
    picker = {
        row["model"]: row["reasoning_config"] for row in list_resolved_models(repo.list_all())
    }
    assert picker[other] is None
    processor = SimpleNamespace(
        _agent_manager=SimpleNamespace(providers=ProviderStore(repo)),
        _thread_registry=SimpleNamespace(get_thread=lambda _: None),
        _user_repo=desktop.services.repos.user_repo,
    )
    captured = []

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured.append(
            {
                k: body[k]
                for k in ("enable_thinking", "reasoning_effort", "thinking_budget")
                if k in body
            }
        )
        return httpx.Response(
            200,
            json={
                "id": "synthetic",
                "object": "chat.completion",
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "OK"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    def upstream(**kwargs):
        return AsyncOpenAI(
            **kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle))
        )

    monkeypatch.setattr("octop.infra.agents.providers.company_runtime.AsyncOpenAI", upstream)
    resolver = CompanyCredentialResolver(desktop.services, asyncio.get_running_loop(), user.id)
    for alias in aliases:
        capability = picker[alias]
        assert capability and capability["toggle"] and capability["default_mode"] == "auto"
        model = credential_model(
            ChatOpenAI(model=alias, api_key=COMPANY_CREDENTIAL_MARKER), resolver
        )
        graph = create_agent(
            model=model, middleware=[ReasoningRequestMiddleware(), TurnPolicyMiddleware()]
        )
        captured.clear()
        for mode in (None, "disabled", "enabled", "auto"):
            overrides = GlobalProcessor._resolve_reasoning_overrides(
                processor,
                user_id=user.id,
                thread_id="fiction",
                model_ref=f"{COMPANY_PROVIDER}/{alias}",
                meta={"reasoning_mode": mode},
            )
            await graph.ainvoke(
                {"messages": [{"role": "user", "content": "synthetic"}]},
                config={"configurable": {CONFIG_KEY: overrides}},
            )
        assert captured == [{}, {"enable_thinking": False}, {"enable_thinking": True}, {}]
        captured.clear()
        ref = f"{COMPANY_PROVIDER}/{alias}"
        text = "简要列明每月租金3000元的借贷分录。"
        for manual in (None, True, False):
            req = {"configurable": {"model": ref}}
            if manual is not None:
                req["configurable"][CONFIG_KEY] = {"extra_body": {"enable_thinking": manual}}
            configure_turn(req, ref, text)
            await graph.ainvoke({"messages": [{"role": "user", "content": text}]}, config=req)
        auto = {"enable_thinking": True, "thinking_budget": 256} if alias == "qwen3.8-flash" else {}
        assert captured == [auto, {"enable_thinking": True}, {"enable_thinking": False}]
