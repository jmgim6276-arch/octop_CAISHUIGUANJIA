"""Operator-only, on-demand Beijing Model Studio quota snapshots.

https://help.aliyun.com/zh/model-studio/list-quotas
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from octop.infra.company_accounts.model_tokens import workspace_origin
from octop.infra.company_accounts.models import CompanyModels
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User


class _Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace: str = Field(pattern=r"^(ws|llm)-[A-Za-z0-9-]+$", max_length=63)
    api_key: SecretStr = Field(repr=False)


Count = Annotated[int, Field(strict=True, ge=0)]
Seconds = Annotated[int, Field(strict=True, gt=0)]


class QuotaLimits(BaseModel):
    # Missing values must never be interpreted as explicit null (unlimited).
    request_limit: Count | None
    request_limit_period: Seconds | None = Field(description="Request window in seconds")
    usage_limit: Count | None
    usage_limit_period: Seconds | None = Field(description="Usage window in seconds")
    usage_limit_field: Literal["total_tokens", "input_tokens", "output_tokens"] | None
    async_user_queue_limit: Count | None
    async_user_concurrency_limit: Count | None

    @model_validator(mode="after")
    def validate_periods(self) -> QuotaLimits:
        if (self.request_limit is None) != (self.request_limit_period is None):
            raise ValueError("missing request limit or period")
        if (self.usage_limit is None) != (self.usage_limit_period is None) or (
            (self.usage_limit is None) != (self.usage_limit_field is None)
        ):
            raise ValueError("inconsistent usage limit")
        return self


class QuotaSnapshot(BaseModel):
    model_limit: QuotaLimits | None = Field(description="Null if account limits were not returned")
    workspace_limit: QuotaLimits | None = Field(description="Null if no separate workspace limit")
    workspace_id: str
    model: str


class QuotaResult(BaseModel):
    status: Literal[
        "ok", "unconfigured", "invalid_config", "denied", "throttled", "empty", "unavailable"
    ]
    snapshot: QuotaSnapshot | None = None
    checked_at: int | None = Field(default=None, description="Successful lookup time, Unix seconds")


async def lookup_quota(
    svc: CompanyModels, actor: User, model: str, *, client: httpx.AsyncClient
) -> QuotaResult:
    svc.accounts.require_operator(actor)
    if not any(item.id == model for item in svc.catalog().models):
        raise OctopError(ErrorCode.NOT_FOUND, "unknown catalog model")

    # The authority has a dedicated credential for lookup. Never fall back to a customer key.
    path = os.environ.get("KXCZ_BAILIAN_QUOTA_FILE")
    if not path:
        return QuotaResult(status="unconfigured")
    try:
        raw = await asyncio.to_thread(Path(path).read_text, encoding="utf-8-sig")
        settings = _Settings.model_validate_json(raw)
        origin = workspace_origin(settings.workspace)
        key = settings.api_key.get_secret_value()
        if not key.startswith("sk-") or not key.isascii() or not key.isprintable() or " " in key:
            return QuotaResult(status="invalid_config")
    except (OSError, ValueError):
        return QuotaResult(status="invalid_config")

    try:
        async with asyncio.timeout(10):
            response = await client.get(
                f"{origin}/api/v1/models/limits",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                params={"model": model},
                follow_redirects=False,
                timeout=6,
            )
        if response.status_code in (401, 403):
            return QuotaResult(status="denied")
        if response.status_code == 429:
            return QuotaResult(status="throttled")
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict) or body.get("success") is not True:
            return QuotaResult(status="unavailable")
        quotas = body["output"]["quotas"]
        if quotas == []:
            return QuotaResult(status="empty")
        if not isinstance(quotas, list) or len(quotas) != 1:
            return QuotaResult(status="unavailable")
        snapshot = QuotaSnapshot.model_validate(quotas[0])
        if snapshot.workspace_id != settings.workspace or snapshot.model != model:
            return QuotaResult(status="unavailable")
        return QuotaResult(status="ok", snapshot=snapshot, checked_at=int(time.time()))
    except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError):
        # Provider errors and validation exceptions can contain credentials and raw bodies.
        return QuotaResult(status="unavailable")
