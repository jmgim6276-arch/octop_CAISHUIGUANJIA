from __future__ import annotations

import json
from pathlib import Path

import pytest

from octop.config import OctopConfig
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.setup.company_models import load_company_provider, select_company_model


def test_missing_company_configuration_does_not_offer_fake_models() -> None:
    assert load_company_provider(OctopConfig()) is None


def test_company_configuration_never_exposes_credentials_in_errors(tmp_path: Path) -> None:
    path = tmp_path / "company.json"
    secret = "test-secret-not-for-errors"
    path.write_text(json.dumps({"api_key": secret}), encoding="utf-8")
    with pytest.raises(OctopError) as captured:
        load_company_provider(OctopConfig(company_model_file=str(path)))
    assert captured.value.code == ErrorCode.COMPANY_MODEL_CONFIG_INVALID
    assert secret not in str(captured.value)


def test_company_choices_reject_unapproved_ids_and_keep_default_optional(tmp_path: Path) -> None:
    path = tmp_path / "company.json"
    path.write_text(
        json.dumps(
            {
                "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "api_key": "fake-unit-test-key",
                "models": [{"id": "qwen3.7-plus", "name": "Qwen Plus"}],
            }
        ),
        encoding="utf-8",
    )
    config = OctopConfig(company_model_file=str(path))
    provider, model = select_company_model(config, "qwen3.7-plus")
    assert provider.default_model is None
    assert model.id == "qwen3.7-plus"
    assert "fake-unit-test-key" not in repr(provider)
    with pytest.raises(OctopError) as captured:
        select_company_model(config, "unknown-model")
    assert captured.value.code == ErrorCode.COMPANY_MODEL_UNAVAILABLE
