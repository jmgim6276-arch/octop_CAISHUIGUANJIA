"""Bounded, pre-output throttling for direct company Model Studio calls."""

from __future__ import annotations

import asyncio
import logging
import math
import random
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any

from langchain_core.exceptions import ModelError
from openai import APIError

from octop.infra.agents.providers.bailian_limits import (
    SPECIFICATIONS,
    ModelLimits,
    company_priority,
    company_tier,
)
from octop.infra.metrics import METRICS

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


def rejected_before_generation(exc: Exception) -> bool:
    """A single explicit HTTP refusal, never a stream event or an unknown failure."""
    from openai import RateLimitError

    if not isinstance(exc, RateLimitError) or _kind(exc) not in _TRANSIENT.values():
        return False
    response = exc.response
    if (
        response.status_code != 429
        or response.history
        or response.request.method != "POST"
        or not response.request.url.path.endswith("/chat/completions")
        or response.request.headers.get("x-stainless-retry-count") != "0"
    ):
        return False
    try:
        data = response.json()
    except ValueError:
        return False
    if not isinstance(data, dict) or set(data) - {"error", "request_id", "id"}:
        return False
    error = data.get("error")
    return (
        isinstance(error, dict)
        and not set(error) - {"message", "code", "type", "param", "id", "request_id"}
        and str(error.get("code", "")).lower() in _TRANSIENT
        and all(value is None or isinstance(value, str) for value in error.values())
    )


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


@dataclass
class _Window:
    cooldown: float = 0
    next_slot: float = 0


class ModelPressure:
    """Share a short cooldown across concurrent calls on this desktop, never their keys."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._windows: dict[str, _Window] = {}

    def defer(self, model: str, seconds: float) -> None:
        with self._lock:
            window = self._windows.setdefault(model, _Window())
            window.cooldown = max(window.cooldown, time.monotonic() + min(seconds, 60))
            window.next_slot = max(window.next_slot, window.cooldown)

    def cooling(self, model: str) -> bool:
        with self._lock:
            window = self._windows.get(model)
            return bool(window and window.next_slot > time.monotonic())

    def delay(self, model: str, budget: float, *, resumed: bool = False) -> float:
        with self._lock:
            if budget < 0:
                raise CompanyCallStopped("HTTP 429 company model busy")
            window = self._windows.get(model)
            now = time.monotonic()
            # A sleeping caller already reserved a slot. Respect new provider
            # cooldowns but never make waiters chase one another's reservations.
            if window is None or (resumed and window.cooldown <= now):
                return 0
            remaining = window.next_slot - now
            if remaining <= 0:
                self._windows.pop(model, None)
                return 0
            if remaining > budget:
                raise CompanyCallStopped("HTTP 429 company model busy")
            # Only reserve a slot for a call that can actually wait for it.
            window.next_slot += 0.15
            return remaining


class CompanyCall:
    """One SDK inference step, including retries across compatible account models."""

    def __init__(
        self,
        model: str,
        pressure: ModelPressure,
        *,
        max_output: int = 0,
        needs_image: bool = False,
        input_bound: Callable[[], int] | None = None,
        needs_thinking_options: bool = False,
    ) -> None:
        self.model = model
        self.primary = model
        self.max_output = max_output
        self.needs_image = needs_image
        self._input_bound = input_bound
        self._needs_thinking_options = needs_thinking_options
        self._limits: Mapping[str, ModelLimits] = {}
        self._tried: set[str] = set()
        self._catalog: Any = None
        self.pressure = pressure
        self.started = time.monotonic()
        self.retries = 0
        self.emitted = False

    def _remember_catalog(self, credential: Any) -> None:
        self._catalog = getattr(credential, "catalog", None)
        self._limits = getattr(credential, "model_limits", {})

    def _fits(self, other: str) -> bool:
        # A successful catalog probe does not imply equal context windows or
        # support for Qwen-specific request options on another family.
        if self._needs_thinking_options and not other.lower().startswith("qwen"):
            return False
        limits = self._limits.get(other) or SPECIFICATIONS.get(other)
        primary = self._limits.get(self.primary) or SPECIFICATIONS.get(self.primary)
        if limits is None:
            # Only short plain requests can use an unprofiled, validated model.
            return not (self.max_output or self.needs_image) and (
                self._input_bound is None or self._input_bound() <= 8192
            )
        if self.max_output > limits.max_output_tokens:
            return False
        if self._input_bound and (
            not primary
            or limits.max_input_tokens < primary.max_input_tokens
            or limits.context_window < primary.context_window
        ):
            return self._input_bound() <= min(
                limits.max_input_tokens, limits.context_window - self.max_output
            )
        return True

    def _compatible(self, candidate: Any) -> bool:
        return (
            candidate.enabled
            and "text" in candidate.input
            and (not self.needs_image or "image" in candidate.input)
            and self._fits(candidate.id)
        )

    def _switch(self) -> bool:
        if self.emitted or not self._catalog:
            return False
        available = {m.id: m for m in self._catalog.models if m.enabled}
        if self.primary not in available:
            return False
        # Give each tier a chance within the three-attempt budget. With only
        # one or two tiers available, reuse a tier with a different model.
        tried_tiers = {company_tier(name) for name in self._tried | {self.primary, self.model}}
        default = getattr(self._catalog, "default_model", "")
        for other in sorted(
            available,
            key=lambda name: (company_tier(name) in tried_tiers, company_priority(name, default)),
        ):
            if (
                other == self.model
                or other in self._tried
                or "/" in other
                or self.pressure.cooling(other)
                or not self._compatible(available[other])
            ):
                continue
            logger.info("Company model switch from=%s to=%s", self.model, other)
            METRICS.inc("company_model_switches_total")
            self.model = other
            return True
        return False

    def prefer_ready(self, credential: Any) -> None:
        """Route a new step around a known cooldown, using this member's live catalog."""
        self._remember_catalog(credential)
        if self.pressure.cooling(self.model):
            self._switch()

    def delay(self, *, resumed: bool = False) -> float:
        try:
            return self.pressure.delay(
                self.model, _WAIT_BUDGET - (time.monotonic() - self.started), resumed=resumed
            )
        except CompanyCallStopped:
            METRICS.inc("company_model_queue_rejected_total")
            raise

    @contextmanager
    def _queued(self) -> Iterator[None]:
        METRICS.inc("company_model_queued_total")
        METRICS.inc("company_model_waiting")
        try:
            yield
        finally:
            METRICS.inc("company_model_waiting", -1)

    def wait(self) -> None:
        if delay := self.delay():
            with self._queued():
                while delay:
                    time.sleep(delay)
                    delay = self.delay(resumed=True)

    async def await_slot(self) -> None:
        if delay := self.delay():
            with self._queued():
                while delay:
                    await asyncio.sleep(delay)
                    delay = self.delay(resumed=True)

    @contextmanager
    def attempt(self) -> Iterator[None]:
        if self.retries:
            METRICS.inc("company_model_retries_total")
        try:
            yield
        except Exception as exc:
            self.failed(exc)
        else:
            if self.retries:
                METRICS.inc("company_model_recovered_total")

    def options(self, credential: Any) -> dict[str, Any]:
        self._remember_catalog(credential)
        if self.model != self.primary:
            # A new credential can change limits or modalities while a retry waits.
            # Revalidate before creating either an SDK request or a usage event.
            current = {m.id: m for m in self._catalog.models if m.enabled} if self._catalog else {}
            if (
                self.primary not in current
                or self.model not in current
                or not self._compatible(current[self.model])
            ):
                raise CompanyCallStopped("company model catalog changed before retry")
        self._tried.add(self.model)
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
        if getattr(exc, "status_code", None) == 429:
            METRICS.inc("company_model_429_total")
        elif kind in _TRANSIENT.values():
            METRICS.inc("company_model_stream_throttles_total")
        if kind in _TRANSIENT.values():
            headers = getattr(getattr(exc, "response", None), "headers", {})
            delay = max(_retry_after(headers), random.uniform(0.6, 1.0) * 2**self.retries)
            self.pressure.defer(self.model, delay)
        elapsed = time.monotonic() - self.started
        can_retry = bool(
            delay and not self.emitted and self.retries < _MAX_RETRIES and elapsed < _WAIT_BUDGET
        )
        rejected = self.model
        switched = can_retry and self._switch()
        retry = switched or (can_retry and elapsed + delay <= _WAIT_BUDGET)
        logger.warning(
            "Company model=%s reason=%s attempt=%d elapsed_ms=%d retry=%s delay_ms=%d partial=%s",
            re.sub(r"[^a-zA-Z0-9._-]", "_", rejected)[:100],
            kind or "interrupted",
            self.retries + 1,
            elapsed * 1000,
            retry,
            min(delay, 60) * 1000 if retry and not switched else 0,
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
