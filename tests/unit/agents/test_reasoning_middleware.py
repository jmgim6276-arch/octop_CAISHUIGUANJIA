import json

import httpx
import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest
from langchain_anthropic import ChatAnthropic
from langchain_openai import ChatOpenAI
from octop_harness.config import ModelConfig, ProviderConfig
from octop_harness.llm.factory import build_chat_model
from openai import AsyncOpenAI

from octop.infra.agents.middleware import reasoning
from octop.infra.agents.providers.reasoning import (
    reasoning_capability,
    reasoning_request_parameters,
)


@pytest.mark.parametrize(
    ("mode", "effort", "expected"),
    [
        ("auto", None, {}),
        ("enabled", "low", {"enable_thinking": True, "reasoning_effort": "low"}),
        ("disabled", "high", {"enable_thinking": False}),
    ],
)
async def test_aliyun_reasoning_reaches_wire_through_agent_without_mutating_shared_model(
    mode, effort, expected
) -> None:
    captured = []

    def handle(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "synthetic",
                "object": "chat.completion",
                "model": "glm-5.2",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "OK"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    endpoint = "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
    model = build_chat_model(
        ProviderConfig(id="synthetic", base_url=endpoint, api_key="test-only"),
        ModelConfig(id="glm-5.2"),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http_client:
        client = AsyncOpenAI(api_key="test-only", base_url=endpoint, http_client=http_client)
        model.async_client = client.chat.completions
        graph = create_agent(model=model, middleware=[reasoning.ReasoningRequestMiddleware()])
        overrides = reasoning_request_parameters(
            reasoning_capability({"id": "glm-5.2"}, base_url=endpoint), mode=mode, effort=effort
        )
        await graph.ainvoke(
            {"messages": [{"role": "user", "content": "synthetic request"}]},
            config={"configurable": {reasoning.CONFIG_KEY: overrides}},
        )
        await graph.ainvoke({"messages": [{"role": "user", "content": "independent auto turn"}]})

    assert len(captured) == 2
    assert {
        key: captured[0][key]
        for key in ("enable_thinking", "reasoning_effort")
        if key in captured[0]
    } == expected
    assert "extra_body" not in captured[0]
    assert not any(key in captured[1] for key in ("enable_thinking", "reasoning_effort"))
    assert not model.extra_body


def test_reasoning_middleware_updates_openai_field_and_extra_body(monkeypatch) -> None:
    monkeypatch.setattr(
        reasoning,
        "get_config",
        lambda: {
            "configurable": {
                reasoning.CONFIG_KEY: {
                    "model_fields": {"reasoning_effort": "high"},
                    "extra_body": {"thinking": {"type": "enabled"}},
                }
            }
        },
    )
    model = ChatOpenAI(model="gpt-5.4", api_key="test")
    request = ModelRequest(model=model, messages=[])

    configured = reasoning._configured_request(request)

    assert configured.model is not model
    assert configured.model.reasoning_effort == "high"
    assert configured.model.extra_body == {"thinking": {"type": "enabled"}}


def test_reasoning_middleware_updates_native_anthropic_fields(monkeypatch) -> None:
    monkeypatch.setattr(
        reasoning,
        "get_config",
        lambda: {
            "configurable": {
                reasoning.CONFIG_KEY: {
                    "model_fields": {
                        "thinking": {"type": "adaptive"},
                        "reasoning_effort": "high",
                    }
                }
            }
        },
    )
    model = ChatAnthropic(model="claude-opus-4-6", api_key="test", max_tokens=1024)
    request = ModelRequest(model=model, messages=[])

    configured = reasoning._configured_request(request)

    assert configured.model.thinking == {"type": "adaptive"}
    assert configured.model.reasoning_effort == "high"
