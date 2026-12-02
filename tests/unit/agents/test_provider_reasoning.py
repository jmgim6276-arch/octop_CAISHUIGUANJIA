import pytest

from octop.infra.agents.providers.reasoning import (
    reasoning_capability,
    reasoning_request_parameters,
)


@pytest.mark.parametrize("model_id", ["glm-5.2", "glm-5.2-fast-preview"])
def test_aliyun_glm_52_exposes_documented_effort_without_changing_default(model_id) -> None:
    capability = reasoning_capability(
        {"id": model_id},
        base_url="https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
    )
    assert capability is not None
    assert capability["efforts"] == ["none", "minimal", "low", "medium", "high", "xhigh", "max"]
    assert capability["default_effort"] is None
    assert reasoning_request_parameters(capability, mode="auto", effort=None) == {}
    assert reasoning_request_parameters(capability, mode="enabled", effort="low") == {
        "extra_body": {"enable_thinking": True, "reasoning_effort": "low"}
    }
    assert reasoning_request_parameters(capability, mode="disabled", effort="high") == {
        "extra_body": {"enable_thinking": False}
    }


def test_aliyun_glm_effort_preserves_explicit_capability_and_other_providers() -> None:
    explicit = {"id": "glm-5.2", "reasoning_config": {"adapter": "dashscope", "efforts": []}}
    capability = reasoning_capability(
        explicit, base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
    )
    assert capability is not None and capability["efforts"] == []
    for url in (
        None,
        "https://[",
        "https://api.z.ai/api/paas/v4",
        "https://dashscope.aliyuncs.com.example.org/v1",
    ):
        capability = reasoning_capability({"id": "glm-5.2"}, base_url=url)
        assert capability is not None and capability["efforts"] == []


def test_aliyun_glm_preset_offers_same_efforts_as_installed_models() -> None:
    from octop.infra.agents.providers.presets import _reasoning_profile

    profile = _reasoning_profile("dashscope", "glm-5.2")
    assert profile is not None
    assert profile["efforts"] == ["none", "minimal", "low", "medium", "high", "xhigh", "max"]
    assert profile["default_mode"] == "auto"


def test_reasoning_capability_accepts_token_plan_thinking_option() -> None:
    capability = reasoning_capability({"id": "glm-5", "options": {"thinking": {"type": "enabled"}}})
    assert capability is not None
    assert capability["toggle"] is True
    assert capability["default_mode"] == "enabled"


def test_known_token_plan_model_is_detected_without_saved_metadata() -> None:
    capability = reasoning_capability({"id": "kimi-k2.5"})
    assert capability is not None
    assert capability["toggle"] is True
    assert capability["default_mode"] == "enabled"


def test_aliyun_glm_52_without_metadata_can_disable_thinking() -> None:
    capability = reasoning_capability(
        {"id": "glm-5.2"},
        base_url="https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
    )
    assert capability is not None
    assert reasoning_request_parameters(capability, mode="disabled", effort=None) == {
        "extra_body": {"enable_thinking": False}
    }


def test_glm_53_is_not_offered_an_unsupported_disable_switch() -> None:
    capability = reasoning_capability({"id": "glm-5.3"})
    assert capability is not None and capability["toggle"] is False
    assert reasoning_request_parameters(capability, mode="disabled", effort=None) == {}


def test_minimax_token_plan_reasoning_is_always_on() -> None:
    capability = reasoning_capability(
        {"id": "minimax-m2.7", "options": {"thinking": {"type": "enabled"}}}
    )
    assert capability is not None
    assert capability["toggle"] is False
    assert capability["default_mode"] == "enabled"


def test_deepseek_v4_uses_nested_effort_parameter() -> None:
    for base_url in (
        "https://api.lkeap.cloud.tencent.com/plan/v3",
        "https://tokenhub.tencentmaas.com/plan/v3",
    ):
        capability = reasoning_capability(
            {
                "id": "deepseek-v4-pro-202606",
                "options": {"thinking": {"type": "enabled"}},
            },
            base_url=base_url,
        )
        assert capability is not None
        assert capability["efforts"] == ["high", "max"]
        assert reasoning_request_parameters(capability, mode="enabled", effort="max") == {
            "extra_body": {"thinking": {"type": "enabled", "reasoning_effort": "max"}}
        }


def test_explicit_capability_filters_unsupported_effort() -> None:
    capability = reasoning_capability(
        {
            "id": "reasoner",
            "reasoning_config": {
                "supported": True,
                "toggle": True,
                "efforts": ["low", "high"],
            },
        }
    )
    assert reasoning_request_parameters(capability, mode="disabled", effort="max") == {
        "extra_body": {"thinking": {"type": "disabled"}}
    }


def test_openai_adapter_maps_disable_to_none_effort_without_thinking() -> None:
    capability = reasoning_capability(
        {
            "id": "gpt-5.4",
            "reasoning_config": {
                "adapter": "openai_reasoning_effort",
                "efforts": ["low", "medium", "high", "xhigh"],
            },
        }
    )
    assert reasoning_request_parameters(capability, mode="disabled", effort=None) == {
        "model_fields": {"reasoning_effort": "none"}
    }


def test_anthropic_adaptive_uses_native_model_fields() -> None:
    capability = reasoning_capability(
        {
            "id": "claude-opus-4-6",
            "reasoning_config": {
                "adapter": "anthropic_adaptive",
                "efforts": ["low", "medium", "high", "max"],
            },
        }
    )
    assert reasoning_request_parameters(capability, mode="enabled", effort="high") == {
        "model_fields": {"thinking": {"type": "adaptive"}, "reasoning_effort": "high"}
    }


def test_dashscope_token_budget_uses_compatible_body_fields() -> None:
    capability = reasoning_capability(
        {
            "id": "qwen3.5-plus",
            "reasoning_config": {
                "adapter": "dashscope",
                "effort_type": "token_budget",
                "efforts": ["4096", "8192"],
            },
        }
    )
    assert reasoning_request_parameters(capability, mode="enabled", effort="8192") == {
        "extra_body": {"enable_thinking": True, "thinking_budget": 8192}
    }


def test_openrouter_uses_normalized_reasoning_object() -> None:
    capability = reasoning_capability(
        {
            "id": "anthropic/claude-sonnet-4",
            "reasoning_config": {
                "adapter": "openrouter",
                "efforts": ["low", "medium", "high"],
            },
        }
    )
    assert reasoning_request_parameters(capability, mode="enabled", effort="high") == {
        "extra_body": {"reasoning": {"enabled": True, "effort": "high"}}
    }


def test_status_only_model_does_not_emit_fake_controls() -> None:
    capability = reasoning_capability(
        {
            "id": "minimax-m2.7",
            "reasoning_config": {
                "adapter": "status_only",
                "toggle": False,
                "efforts": ["low", "high"],
            },
        }
    )
    assert capability is not None
    assert capability["efforts"] == []
    assert reasoning_request_parameters(capability, mode="disabled", effort="high") == {}
