"""Host-managed model choices. Credentials never belong in the browser's draft."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field, SecretStr, model_validator

from octop.config import OctopConfig
from octop.infra.errors import ErrorCode, OctopError

if TYPE_CHECKING:
    from octop.infra.db.services import SharedServices


class CompanyModel(BaseModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    input: list[str] = Field(default_factory=lambda: ["text"])
    reasoning: bool = False


class CompanyProvider(BaseModel):
    name: str = Field(default="company", min_length=1)
    type: Literal["openai", "anthropic"] = "openai"
    base_url: str = Field(min_length=1)
    api_key: SecretStr
    models: list[CompanyModel] = Field(min_length=1)
    default_model: str | None = None

    @model_validator(mode="after")
    def validate_choices(self) -> CompanyProvider:
        ids = [model.id for model in self.models]
        if len(set(ids)) != len(ids) or any(not mid.strip() for mid in ids):
            raise ValueError("invalid model identifiers")
        if not self.api_key.get_secret_value().strip():
            raise ValueError("credential missing")
        if not self.base_url.startswith(("https://", "http://")):
            raise ValueError("invalid provider URL")
        if self.default_model and self.default_model not in ids:
            raise ValueError("default model missing from choices")
        return self


def load_company_provider(config: OctopConfig) -> CompanyProvider | None:
    """Read only the operator-selected host file; never accept a path from the API."""
    if not config.company_model_file:
        return None
    path = Path(config.company_model_file).expanduser()
    if not path.exists():
        return None
    try:
        return CompanyProvider.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # Validation errors can include input values. Do not return or log them.
        raise OctopError(
            ErrorCode.COMPANY_MODEL_CONFIG_INVALID,
            "invalid company model configuration",
            status=503,
        ) from None


def select_company_model(
    config: OctopConfig, model_id: str
) -> tuple[CompanyProvider, CompanyModel]:
    provider = load_company_provider(config)
    if provider is not None:
        for model in provider.models:
            if model.id == model_id:
                return provider, model
    raise OctopError(ErrorCode.COMPANY_MODEL_UNAVAILABLE, "company model unavailable", status=400)


def provision_company_provider(services: SharedServices) -> None:
    """Publish approved host choices for both new and existing installations.

    Leave the active model unchanged: a user chooses it in setup or the model picker.
    """
    provider = load_company_provider(services.config)
    if provider is None:
        return
    models = json.dumps([{"enabled": True, **model.model_dump()} for model in provider.models])
    repository = services.provider_repo
    existing = repository.get_by_name(provider.name)
    if existing is None:
        repository.create(
            name=provider.name,
            kind=provider.type,
            base_url=provider.base_url,
            api_key=provider.api_key.get_secret_value(),
            models_json=models,
        )
    else:
        repository.update(
            existing.id,
            kind=provider.type,
            base_url=provider.base_url,
            api_key=provider.api_key.get_secret_value(),
            models_json=models,
            enabled=True,
        )
