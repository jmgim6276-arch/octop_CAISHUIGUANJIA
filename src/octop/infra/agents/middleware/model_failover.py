"""Health-aware and context-safe model failover for AUTO-routed turns."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterator, Sequence
from copy import copy
from typing import Any, Literal, cast

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain.agents.middleware.model_retry import ModelRetryMiddleware
from langchain_core.messages import AIMessage
from langgraph.errors import GraphBubbleUp
from octop_harness.context_usage import breakdown_from_model_request
from octop_harness.middleware.runtime import runtime_config
from octop_harness.middleware.turn_model import latest_human_needs_multimodal

from octop.i18n.domains.stream import model_retry_failure_prompt
from octop.infra.agents.middleware.reasoning import CONFIG_KEY as REASONING_OVERRIDES
from octop.infra.agents.providers.company_throttle import CompanyCallStopped
from octop.infra.agents.providers.health import (
    FailureScope,
    ModelHealthRegistry,
    classify_model_failure,
)
from octop.infra.agents.providers.store import AutoRouteCandidate
from octop.infra.agents.settings.runtime_limits import CONFIGURABLE_MAX_INPUT_TOKENS

logger = logging.getLogger(__name__)

AUTO_ROUTE_CONFIG_KEY = "octop_auto_route"
_CONTEXT_SAFETY_RATIO = 0.9


def _configurable(request: ModelRequest[Any]) -> dict[str, Any]:
    config = runtime_config(request)
    configurable = config.get("configurable") if isinstance(config, dict) else None
    return configurable if isinstance(configurable, dict) else {}


def _estimated_input_tokens(request: ModelRequest[Any]) -> int:
    return sum(breakdown_from_model_request(request).values())


def _fits_context(
    candidate: AutoRouteCandidate,
    estimated_tokens: int,
    route_cap: int | None = None,
) -> bool:
    cap = candidate.max_input_tokens
    if route_cap is not None and route_cap > 0:
        cap = min(cap, route_cap) if cap > 0 else route_cap
    if cap <= 0:
        return True
    return estimated_tokens <= int(cap * _CONTEXT_SAFETY_RATIO)


class SafeModelFailoverMiddleware(AgentMiddleware[Any, Any]):
    """Retry one model, then switch only for AUTO and safe failure classes."""

    def __init__(
        self,
        *,
        health: ModelHealthRegistry,
        candidates: Callable[[str, bool], Sequence[AutoRouteCandidate]],
        model_for_ref: Callable[[str], Any],
        max_retries: int,
        initial_delay: float,
        max_delay: float,
        on_failure: Callable[[Exception], str] | Literal["error"] | None = None,
    ) -> None:
        super().__init__()
        self._health = health
        self._candidates = candidates
        self._model_for_ref = model_for_ref
        self._on_failure = on_failure
        self._retry = ModelRetryMiddleware(
            max_retries=max_retries,
            initial_delay=initial_delay,
            max_delay=max_delay,
            on_failure="error",
        )

    def with_model_factory(
        self, model_for_ref: Callable[[str], Any]
    ) -> SafeModelFailoverMiddleware:
        """Bind backups to the agent's scoped factory without mutating other registrations."""
        scoped = copy(self)
        scoped._model_for_ref = model_for_ref
        return scoped

    def _failure_response(self, exc: Exception) -> ModelResponse[Any]:
        if self._on_failure == "error":
            raise exc
        content = (
            self._on_failure(exc)
            if self._on_failure is not None
            else model_retry_failure_prompt(exc, "en")
        )
        return ModelResponse(result=[AIMessage(content=content)])

    def _route(self, request: ModelRequest[Any]) -> tuple[str, bool]:
        configurable = _configurable(request)
        ref = configurable.get("model")
        return (
            ref.strip() if isinstance(ref, str) else "",
            configurable.get(AUTO_ROUTE_CONFIG_KEY) is True,
        )

    def _fallbacks(self, request: ModelRequest[Any], current_ref: str) -> list[AutoRouteCandidate]:
        needs_multimodal = latest_human_needs_multimodal(list(request.messages or []))
        estimated = _estimated_input_tokens(request)
        raw_route_cap = _configurable(request).get(CONFIGURABLE_MAX_INPUT_TOKENS)
        route_cap = raw_route_cap if isinstance(raw_route_cap, int) else None
        return [
            candidate
            for candidate in self._candidates(current_ref, needs_multimodal)
            if candidate.ref != current_ref
            and self._health.is_routable(candidate.ref)
            and _fits_context(candidate, estimated, route_cap)
        ]

    def _attempts(
        self, request: ModelRequest[Any], current_ref: str, automatic: bool
    ) -> Iterator[tuple[str, Any]]:
        # Never scan a long conversation or instantiate backups on a healthy turn.
        if getattr(type(request.model), "_company_managed_call", False) is True:
            yield current_ref, request.model
            return
        if not automatic or not current_ref or self._health.begin_attempt(current_ref):
            yield current_ref, request.model
        if automatic and current_ref:
            for candidate in self._fallbacks(request, current_ref):
                # The catalog can change after enumeration. Resolve before reserving
                # a half-open probe so a removed model cannot block its siblings.
                try:
                    model = self._model_for_ref(candidate.ref)
                except GraphBubbleUp:
                    raise
                except Exception as exc:
                    logger.warning(
                        "Skipping unavailable AUTO candidate model=%s type=%s",
                        candidate.ref,
                        type(exc).__name__,
                    )
                    continue
                if self._health.begin_attempt(candidate.ref):
                    yield candidate.ref, model

    def _record_failure(self, ref: str, exc: Exception) -> bool:
        if isinstance(exc, CompanyCallStopped):
            self._health.record_failure(ref, kind="company", scope=FailureScope.NONE)
            return False
        decision = classify_model_failure(exc)
        if decision.scope is not FailureScope.NONE:
            self._health.record_failure(ref, kind=decision.kind, scope=decision.scope)
        return decision.failover

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> ModelResponse[Any]:
        current_ref, automatic = self._route(request)
        last_error: Exception | None = None
        for ref, model in self._attempts(request, current_ref, automatic):
            routed = request if model is request.model else request.override(model=model)
            if automatic and ref and ref != current_ref:
                config = _configurable(request)
                config["model"] = ref
                config.pop(REASONING_OVERRIDES, None)
            # A managed model may also have been picked as an AUTO backup.
            if getattr(type(model), "_company_managed_call", False) is True:
                return handler(routed)
            try:
                response = self._retry.wrap_model_call(routed, handler)
            except GraphBubbleUp:
                raise
            except Exception as exc:
                last_error = exc
                may_failover = self._record_failure(ref, exc)
                if not automatic or not may_failover:
                    return self._failure_response(exc)
                logger.warning("AUTO model route failed; trying next candidate: model=%s", ref)
                continue
            self._health.record_success(ref)
            return cast(ModelResponse[Any], response)

        return self._failure_response(
            last_error or RuntimeError("no healthy AUTO model is available")
        )

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        current_ref, automatic = self._route(request)
        last_error: Exception | None = None
        for ref, model in self._attempts(request, current_ref, automatic):
            routed = request if model is request.model else request.override(model=model)
            if automatic and ref and ref != current_ref:
                config = _configurable(request)
                config["model"] = ref
                config.pop(REASONING_OVERRIDES, None)
            if getattr(type(model), "_company_managed_call", False) is True:
                return await handler(routed)
            try:
                response = await self._retry.awrap_model_call(routed, handler)
            except GraphBubbleUp:
                raise
            except Exception as exc:
                last_error = exc
                may_failover = self._record_failure(ref, exc)
                if not automatic or not may_failover:
                    return self._failure_response(exc)
                logger.warning("AUTO model route failed; trying next candidate: model=%s", ref)
                continue
            self._health.record_success(ref)
            return cast(ModelResponse[Any], response)

        return self._failure_response(
            last_error or RuntimeError("no healthy AUTO model is available")
        )


__all__ = [
    "AUTO_ROUTE_CONFIG_KEY",
    "AutoRouteCandidate",
    "SafeModelFailoverMiddleware",
]
