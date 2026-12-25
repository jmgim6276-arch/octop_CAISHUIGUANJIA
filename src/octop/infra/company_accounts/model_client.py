"""Desktop model bootstrap and in-memory per-member temporary credentials."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, SecretStr, field_validator

from octop.infra.agents.providers.bailian_limits import (
    ModelLimits,
    catalog_limits,
    company_priority,
)
from octop.infra.company_accounts.models import CompanyCatalog
from octop.infra.errors import ErrorCode, OctopError

if TYPE_CHECKING:
    from octop.infra.company_accounts.client import CompanyClient

COMPANY_PROVIDER = "kxcz-company"
COMPANY_CREDENTIAL_MARKER = "company-session-required"


class ModelConfiguration(BaseModel):
    model_limits: dict[str, ModelLimits] = Field(default_factory=dict)
    catalog: CompanyCatalog
    base_url: str
    usage_scope: Literal["local_device"]
    phase: Literal["trial", "paid"]
    token_allowance: int = Field(ge=0)
    allowance_expires_at: int

    @field_validator("base_url")
    @classmethod
    def upstream_only(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or parsed.path != "/compatible-mode/v1"
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
            or parsed.port
            or not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9-]{0,62}\.(cn-beijing|ap-southeast-1|us-east-1|cn-hongkong)\.maas\.aliyuncs\.com",
                parsed.netloc,
            )
        ):
            raise ValueError("invalid company model endpoint")
        return value


class ModelCredential(ModelConfiguration):
    usage_ticket: SecretStr | None = Field(default=None, repr=False, exclude=True)
    api_key: SecretStr = Field(repr=False)
    expires_at: int

    @field_validator("api_key")
    @classmethod
    def temporary_only(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith("st-"):
            raise ValueError("temporary credential required")
        return value


class CompanyModelAccess:
    def __init__(self, client: CompanyClient) -> None:
        self.client = client
        self.services = client.services
        self.credentials: dict[int, tuple[str, ModelCredential]] = {}
        self.locks: dict[int, asyncio.Lock] = {}
        self.bootstrap_lock = asyncio.Lock()
        self.refreshed: dict[int, tuple[str, float]] = {}

    async def refresh(self, user_id: int) -> bool:
        """Refresh public catalog metadata at most once per 30 seconds per login."""
        async with self.locks.setdefault(user_id, asyncio.Lock()):
            ref, _ = self._binding(user_id)
            previous = self.refreshed.get(user_id)
            if previous and previous[0] == ref and time.monotonic() - previous[1] < 30:
                return False
            try:
                changed = await self.bootstrap(user_id)
            except OctopError as exc:
                self.services.settings_repo.set(
                    "company:model:status:" + str(user_id), exc.code.value
                )
                self.refreshed[user_id] = (ref, time.monotonic())
                return False
            self.refreshed[user_id] = (ref, time.monotonic())
            return changed

    def status(self, user_id: int) -> dict[str, Any]:
        raw = self.services.settings_repo.get("company:model:configuration:" + str(user_id))
        configuration = None
        if raw:
            with contextlib.suppress(ValueError):
                configuration = ModelConfiguration.model_validate_json(raw).model_dump()
        status = (
            self.services.settings_repo.get("company:model:status:" + str(user_id))
            or "unconfigured"
        )
        if configuration and configuration["allowance_expires_at"] <= time.time():
            status = ErrorCode.COMPANY_MODEL_UNAVAILABLE.value
        return {"status": status, "configuration": configuration}

    def _binding(self, user_id: int) -> tuple[str, dict[str, Any]]:
        ref = self.services.settings_repo.get("company:active:" + str(user_id)) or ""
        return ref, self.client.binding(ref, user_id)

    async def bootstrap(self, user_id: int) -> bool:
        """Only persist public catalog metadata and an unusable marker, never an ST key."""
        async with self.bootstrap_lock:
            ref, binding = self._binding(user_id)
            try:
                config = ModelConfiguration.model_validate(
                    await self.client.request(
                        "models",
                        token=binding["remote_token"],
                    )
                )
            except ValueError:
                raise OctopError(
                    ErrorCode.COMPANY_MODEL_UNAVAILABLE, "invalid company model configuration"
                ) from None
            if config.allowance_expires_at <= time.time():
                raise OctopError(
                    ErrorCode.COMPANY_MODEL_UNAVAILABLE, "company model allowance expired"
                )
            current_ref, _ = self._binding(user_id)
            if current_ref != ref:
                raise OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "company login changed")
            repo = self.services.provider_repo
            row = repo.get_by_name(COMPANY_PROVIDER)
            if row is not None and row.api_key != COMPANY_CREDENTIAL_MARKER:
                raise OctopError(
                    ErrorCode.COMPANY_MODEL_CONFIG_INVALID, "company provider name already used"
                )
            limits = catalog_limits(model.id for model in config.catalog.models)
            limits.update({key: value.model_dump() for key, value in config.model_limits.items()})
            model_rows = [
                {**model.model_dump(exclude={"replacement"}), **limits.get(model.id, {})}
                for model in config.catalog.models
            ]
            # Keep the authority catalog unchanged. Auto leaves thinking to Bailian.
            for model_row in model_rows:
                if model_row["id"] in {"qwen3.8-flash", "qwen3.7-plus"}:
                    model_row["reasoning_config"] = {
                        "adapter": "dashscope",
                        "toggle": True,
                        "default_mode": "auto",
                    }
            # The provider order also feeds the first usable model and vision routes.
            # Do not rewrite the signed-in member's catalog or explicit user pins.
            model_rows.sort(
                key=lambda row: (
                    not row["enabled"],
                    "text" not in row["input"],
                    company_priority(row["id"], config.catalog.default_model),
                )
            )
            if not model_rows[0]["enabled"] or "text" not in model_rows[0]["input"]:
                raise OctopError(
                    ErrorCode.COMPANY_MODEL_UNAVAILABLE, "no enabled company text model"
                )
            automatic_model = model_rows[0]["id"]
            models_json = json.dumps(model_rows, ensure_ascii=False)
            extra_json = json.dumps({"company_managed": True, "stream_usage": True})
            changed = (
                row is None or row.models_json != models_json or row.base_url != config.base_url
            )
            if row is None:
                existing = repo.list_all()
                repo.create(
                    name=COMPANY_PROVIDER,
                    kind="openai",
                    base_url=config.base_url,
                    api_key=COMPANY_CREDENTIAL_MARKER,
                    models_json=models_json,
                    extra_json=extra_json,
                    note="Company-managed model service",
                )
                if not any(provider.enabled and provider.api_key for provider in existing):
                    active, _ = self.services.settings_repo.get_active_model()
                    if not active:
                        self.services.settings_repo.set_active_model(
                            COMPANY_PROVIDER, automatic_model, automatic=True
                        )
            elif changed:
                repo.update(
                    row.id, base_url=config.base_url, models_json=models_json, extra_json=extra_json
                )
            self.services.settings_repo.update_automatic_model(COMPANY_PROVIDER, automatic_model)
            configuration_key = "company:model:configuration:" + str(user_id)
            configuration_json = config.model_dump_json()
            if self.services.settings_repo.get(configuration_key) != configuration_json:
                # In-flight calls hold their own credential object. Only future
                # calls renew so a newly published model is immediately usable.
                self.credentials.pop(user_id, None)
            self.services.settings_repo.set(configuration_key, configuration_json)
            self.services.settings_repo.set("company:model:status:" + str(user_id), "ready")
            return changed

    async def credential(self, user_id: int) -> ModelCredential:
        async with self.locks.setdefault(user_id, asyncio.Lock()):
            ref, binding = self._binding(user_id)
            identity = await self.client.verify(ref, user_id)
            cached = self.credentials.get(user_id)
            if cached and cached[0] == ref and cached[1].expires_at > time.time() + 15:
                return cached[1]
            self.credentials.pop(user_id, None)
            try:
                value = ModelCredential.model_validate(
                    await self.client.request(
                        "model-credentials",
                        body={"report_usage": True},
                        token=binding["remote_token"],
                        timeout=30,
                    )
                )
            except ValueError:
                raise OctopError(
                    ErrorCode.COMPANY_MODEL_UNAVAILABLE, "invalid temporary model credential"
                ) from None
            if (
                value.expires_at <= time.time() + 5
                or value.expires_at
                > min(identity.expires_at, identity.session_expires_at, value.allowance_expires_at)
                or value.expires_at > time.time() + 1800
            ):
                raise OctopError(
                    ErrorCode.COMPANY_MODEL_UNAVAILABLE, "invalid temporary model expiry"
                )
            # A concurrent login/logout must not attach the old session's token to
            # the new identity. Credentials are deliberately not written to DB.
            current_ref, _ = self._binding(user_id)
            if current_ref != ref:
                raise OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "company login changed")
            if value.usage_ticket:
                self.client.usage_queue.register(
                    value.usage_ticket.get_secret_value(), value.expires_at
                )
            self.credentials[user_id] = (ref, value)
            return value

    def clear(self, user_id: int) -> None:
        self.credentials.pop(user_id, None)
        self.refreshed.pop(user_id, None)
