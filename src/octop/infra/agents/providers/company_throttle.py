"""Bounded, pre-output throttling for direct company Model Studio calls."""

from __future__ import annotations

import logging
import math
import random
import re
import threading
import time
from collections.abc import Mapping
from email.utils import parsedate_to_datetime
from typing import Any

from langchain_core.exceptions import ModelError
from openai import APIError

logger = logging.getLogger(__name__)

# Only the initial request may wait in DashScope's burst queue.
_MAX_RETRIES = 2
_WAIT_BUDGET = 8.0
_TRANSIENT = {
    "throttling.ratequota": "requests",
    "limitrequests": "requests",
    "limit_requests": "requests",
    "throttling.allocationquota": "tokens",
    "insufficient_quota": "tokens",
    "throttling.burstrate": "burst",
    "limit_burst_rate": "burst",
    "throttling.concurrency": "concurrency",
    "throttling.serviceoverloaded": "overloaded",
    "throttling.resourceexhausted": "capacity",
    "resourceexhausted": "capacity",
    "rate_limit_exceeded": "requests",
    "too many requests": "requests",
}
_BILLING = {
    "budgetlimitexceeded",
    "prepaidbilloverdue",
    "postpaidbilloverdue",
    "arrearage",
    "insufficient_balance",
    "payment_required",
}


class CompanyCallStopped(ModelError):
    """Final, safe to display. Do not retry in LangChain or switch providers."""


def _kind(exc: Exception) -> str:
    body = getattr(exc, "body", None)
    if not isinstance(body, dict):
        body = {}
    if isinstance(body.get("error"), dict):
        body = body["error"]
    code = str(body.get("code") or getattr(exc, "code", "") or body.get("type") or "").lower()
    message = str(body.get("message", "")).lower()
    if code in _BILLING or "free allocated quota exceeded" in message:
        return "billing"
    status = getattr(exc, "status_code", None)
    # The SDK raises APIError without an HTTP status for an error frame on a
    # successful SSE connection. Transport failures have no structured body.
    frame = status is None and isinstance(exc, APIError) and bool(body)
    if status != 429 and not frame:
        return ""
    if code == "commoditynotpurchased":
        return "subscription"
    if not code and "too many requests" in message:
        return "requests"
    return _TRANSIENT.get(code, "stream_error" if frame else "unknown")


def _retry_after(headers: Mapping[str, str]) -> float:
    raw = headers.get("retry-after")
    if not raw:
        return 0
    try:
        seconds = float(raw)
    except ValueError:
        try:
            seconds = parsedate_to_datetime(raw).timestamp() - time.time()
        except (ValueError, TypeError, OverflowError, OSError):
            return 0
    return max(0, seconds) if math.isfinite(seconds) else 0


class ModelPressure:
    """Share a short cooldown across concurrent calls on this desktop, never their keys."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._until: dict[str, float] = {}

    def defer(self, model: str, seconds: float) -> None:
        with self._lock:
            self._until[model] = max(self._until.get(model, 0), time.monotonic() + min(seconds, 60))

    def delay(self, model: str, budget: float) -> float:
        with self._lock:
            remaining = self._until.get(model, 0) - time.monotonic()
            if remaining <= 0:
                self._until.pop(model, None)
                return 0
            if remaining > budget:
                raise CompanyCallStopped("HTTP 429 company model busy")
            # Only reserve a slot for a call that can actually wait for it.
            self._until[model] += 0.15
            return remaining


class CompanyCall:
    def __init__(self, model: str, pressure: ModelPressure) -> None:
        self.model = model
        self.pressure = pressure
        self.started = time.monotonic()
        self.retries = 0
        self.emitted = False

    def delay(self) -> float:
        return self.pressure.delay(self.model, _WAIT_BUDGET - (time.monotonic() - self.started))

    def options(self, credential: Any) -> dict[str, Any]:
        return {
            "api_key": credential.api_key.get_secret_value(),
            "base_url": credential.base_url,
            "max_retries": 0,
            "default_headers": {"X-DashScope-Wait-Timeout": "0" if self.retries else "3"},
        }

    def failed(self, exc: Exception) -> None:
        kind = _kind(exc)
        if not kind and not self.emitted and not self.retries:
            raise exc
        delay = 0.0
        if kind in _TRANSIENT.values() and not self.emitted:
            headers = getattr(getattr(exc, "response", None), "headers", {})
            delay = max(_retry_after(headers), random.uniform(0.6, 1.0) * 2**self.retries)
            self.pressure.defer(self.model, delay)
        elapsed = time.monotonic() - self.started
        retry = bool(delay and self.retries < _MAX_RETRIES and elapsed + delay <= _WAIT_BUDGET)
        logger.warning(
            "Company model=%s reason=%s attempt=%d elapsed_ms=%d retry=%s delay_ms=%d partial=%s",
            re.sub(r"[^a-zA-Z0-9._-]", "_", self.model)[:100],
            kind or "interrupted",
            self.retries + 1,
            elapsed * 1000,
            retry,
            min(delay, 60) * 1000 if retry else 0,
            self.emitted,
        )
        if retry:
            self.retries += 1
            return
        if self.emitted:
            raise CompanyCallStopped("company model stream interrupted after output") from None
        if kind == "billing":
            raise CompanyCallStopped("company model insufficient balance or budget") from None
        if kind == "subscription":
            raise CompanyCallStopped("company model access denied") from None
        if not kind or kind == "stream_error":
            raise CompanyCallStopped("company model service unavailable") from None
        raise CompanyCallStopped(f"HTTP 429 company model busy ({kind})") from None
