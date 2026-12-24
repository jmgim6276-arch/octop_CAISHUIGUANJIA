"""Probe the selected company model with the logged-in member's ephemeral credential."""

from __future__ import annotations

import time
from typing import Any

import httpx
from openai import APIError, APIStatusError, AsyncOpenAI

from octop.infra.agents.providers.company_throttle import rejected_before_generation
from octop.infra.company_accounts.model_client import CompanyModelAccess
from octop.infra.errors import ErrorCode, OctopError


def _usage(data: Any) -> dict[str, int] | None:
    usage = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(usage, dict):
        return None
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    total = usage.get("total_tokens")
    if (
        type(prompt) is not int
        or not 0 <= prompt <= 10**7
        or type(completion) is not int
        or not 0 <= completion <= 10**7
        or type(total) is not int
        or total <= 0
        or total != prompt + completion
    ):
        return None
    return {"input_tokens": prompt, "output_tokens": completion, "total_tokens": total}


async def probe_company_model(
    models: CompanyModelAccess, user_id: int, model_id: str | None, client: httpx.AsyncClient
) -> dict[str, Any]:
    started = time.monotonic()
    async with models.client.track_task(user_id):
        credential = await models.credential(user_id)
        selected = model_id or credential.catalog.default_model
        if not any(m.id == selected and m.enabled for m in credential.catalog.models):
            raise OctopError(
                ErrorCode.COMPANY_MODEL_RETIRED,
                "company model retired",
                details={"model": selected},
            )
        ticket = credential.usage_ticket
        if not ticket or not ticket.get_secret_value() or client.follow_redirects:
            raise OctopError(ErrorCode.COMPANY_MODEL_UNAVAILABLE, "company probe unavailable")

        # Never forward an editable provider URL or headers. Probe the exact selected model
        # once, with the same burst-queue budget and explicit HTTP refusal rules as chat.
        upstream = AsyncOpenAI(
            api_key=credential.api_key.get_secret_value(),
            base_url=credential.base_url,
            http_client=client,
            max_retries=0,
            default_headers={"X-DashScope-Wait-Timeout": "3"},
            timeout=30,
        )
        queue = models.client.usage_queue
        try:
            event = queue.start(
                ticket.get_secret_value(), selected, "model-probe", int(time.time())
            )
        except ValueError:
            raise OctopError(ErrorCode.COMPANY_MODEL_UNAVAILABLE, "invalid usage receipt") from None
        try:
            reply = await upstream.chat.completions.with_raw_response.create(
                model=selected,
                messages=[{"role": "user", "content": "ping"}],
                max_tokens=8,
                stream=False,
            )
        except APIStatusError as exc:
            if rejected_before_generation(exc):
                queue.discard_rejected(event)
            return {"ok": False, "error": f"Model API HTTP {exc.status_code}"}
        except (APIError, httpx.RequestError):
            return {"ok": False, "error": "Model endpoint unreachable"}
        # Unknown outcomes must stay pending. A valid usage record is billable even
        # when the reply cannot be displayed, and is retried by the normal sync worker.
        try:
            data = reply.http_response.json()
        except ValueError:
            return {"ok": False, "error": "Invalid model response"}
        usage = _usage(data)
        if not usage:
            return {"ok": False, "error": "Missing or invalid model usage"}
        queue.finish(event, usage)
        choices = data.get("choices")
        if (
            not isinstance(choices, list)
            or not choices
            or not isinstance(choices[0], dict)
            or not isinstance(choices[0].get("message"), dict)
        ):
            return {"ok": False, "error": "Invalid model response"}
        return {"ok": True, "latency_ms": int((time.monotonic() - started) * 1000)}
