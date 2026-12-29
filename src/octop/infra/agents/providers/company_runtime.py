"""Per-invocation company credentials, including synchronous memory workers.

The harness currently exposes no factory argument on manager registration. Keep
that compatibility seam here, using a context-local factory during registration
so parallel compilation workers never exchange their agents' owners.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from typing import Any, ClassVar

from octop_harness import HarnessAgentManager
from octop_harness.llm.factory import ChatModelFactory
from openai import AsyncOpenAI, OpenAI
from pydantic import SecretStr

from octop.infra.agents.middleware.model_failover import SafeModelFailoverMiddleware
from octop.infra.agents.middleware.token_quota import configurable_user_id
from octop.infra.agents.providers.company_throttle import (
    CompanyCall,
    ModelPressure,
    rejected_before_generation,
)
from octop.infra.company_accounts.model_client import COMPANY_CREDENTIAL_MARKER, ModelCredential
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError


class CompanyCredentialResolver:
    def __init__(
        self,
        services: SharedServices,
        loop: asyncio.AbstractEventLoop,
        owner_id: int | None,
        pressure: ModelPressure | None = None,
    ) -> None:
        self.services = services
        self.loop = loop
        self.owner_id = owner_id
        self.pressure = pressure or ModelPressure()

    def user_id(self) -> int:
        user_id = configurable_user_id()
        if user_id is None:
            user_id = self.owner_id
        if user_id is None or isinstance(user_id, bool) or user_id <= 0:
            raise OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "company model member required")
        return user_id

    async def resolve(self, user_id: int, model_id: str) -> ModelCredential:
        client = self.services.company_client
        if client is None:
            raise OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "company login required")
        credential = await client.models.credential(user_id)
        if not any(m.id == model_id and m.enabled for m in credential.catalog.models):
            raise OctopError(
                ErrorCode.COMPANY_MODEL_RETIRED,
                "company model retired",
                details={"model": "kxcz-company/" + model_id},
            )
        return credential

    def resolve_sync(self, model_id: str) -> ModelCredential:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise OctopError(
                ErrorCode.COMPANY_MODEL_UNAVAILABLE, "sync company call requires a worker thread"
            )
        if not self.loop.is_running():
            raise OctopError(ErrorCode.COMPANY_MODEL_UNAVAILABLE, "company runtime stopped")
        future = asyncio.run_coroutine_threadsafe(self.resolve(self.user_id(), model_id), self.loop)
        try:
            return future.result(timeout=45)
        except TimeoutError:
            future.cancel()
            raise OctopError(
                ErrorCode.COMPANY_MODEL_UNAVAILABLE, "credential request timed out"
            ) from None


def credential_model(original: Any, resolver: CompanyCredentialResolver, expert: str = "") -> Any:
    """Preserve harness serialization; resolve secrets only around an actual call."""
    base = type(original)

    @contextmanager
    def meter(credential: ModelCredential, model: str) -> Iterator[Any]:
        """Start before dispatch. Missing final usage keeps the ticket unsealed."""
        from octop.infra.gateway.process.usage_record import message_usage

        ticket = getattr(credential, "usage_ticket", None)
        if not ticket:
            yield lambda message, final=True: None
            return
        client = resolver.services.company_client
        if client is None:
            raise OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "company login required")
        queue = client.usage_queue
        event = queue.start(ticket.get_secret_value(), model, expert, int(time.time()))

        latest: dict[str, Any] | None = None
        observed = False

        def receive(message: Any, final: bool = True) -> None:
            nonlocal latest, observed
            observed = observed or message is not None
            sample = message_usage(message) if message is not None else None
            if sample and sample[1]["total_tokens"]:
                latest = sample[1]
            if final and latest:
                queue.finish(event, latest)

        try:
            yield receive
        except Exception as exc:
            if not observed and rejected_before_generation(exc):
                queue.discard_rejected(event)
            raise

    # Meter the resolved copy, so retries and provider admission remain outside this layer.
    class MeteredModel(base):  # type: ignore[misc, valid-type]
        def _generate(self, *args: Any, **kwargs: Any) -> Any:
            result = super()._generate(*args, **kwargs)
            self._receive_usage(result.generations[0].message)
            return result

        def _stream(self, *args: Any, **kwargs: Any) -> Iterator[Any]:
            for chunk in super()._stream(*args, **kwargs):
                self._receive_usage(chunk.message, final=False)
                yield chunk
            self._receive_usage(None)

        async def _agenerate(self, *args: Any, **kwargs: Any) -> Any:
            result = await super()._agenerate(*args, **kwargs)
            self._receive_usage(result.generations[0].message)
            return result

        async def _astream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
            async for chunk in super()._astream(*args, **kwargs):
                self._receive_usage(chunk.message, final=False)
                yield chunk
            self._receive_usage(None)

    class CredentialModel(MeteredModel):
        # The SDK boundary owns a single retry budget and keeps the approved provider.
        _company_managed_call: ClassVar[bool] = True

        def _new_call(self, args: tuple[Any, ...], kwargs: dict[str, Any]) -> CompanyCall:
            limit = (
                kwargs.get("max_completion_tokens")
                or kwargs.get("max_tokens")
                or getattr(self, "max_tokens", None)
            )
            messages = args[0] if args else kwargs.get("messages", ())
            needs_image = any(
                isinstance(getattr(message, "content", None), list)
                and any(
                    isinstance(block, dict)
                    and block.get("type") in {"image_url", "image", "input_image"}
                    for block in message.content
                )
                for message in messages
            )
            # Only estimate when a throttled call would cross to a smaller or
            # unprofiled model. Keep successful requests on the fast path.
            size: int | None = None

            def input_bound() -> int:
                nonlocal size
                if size is None:
                    size = len(
                        json.dumps(
                            kwargs.get("tools", []), ensure_ascii=False, default=str
                        ).encode()
                    )
                    for message in messages:
                        size += len(str(message).encode()) + 16
                return size

            extra = kwargs.get("extra_body") or getattr(self, "extra_body", None) or {}
            return CompanyCall(
                self.model_name,
                resolver.pressure,
                max_output=limit or 0,
                needs_image=needs_image,
                input_bound=input_bound,
                needs_thinking_options="enable_thinking" in extra or "thinking_budget" in extra,
            )

        def _sync_call(self, args: tuple[Any, ...], kwargs: dict[str, Any]) -> CompanyCall:
            call = self._new_call(args, kwargs)
            if call.pressure.cooling(call.model):
                call.prefer_ready(resolver.resolve_sync(call.model))
            return call

        async def _async_call(self, args: tuple[Any, ...], kwargs: dict[str, Any]) -> CompanyCall:
            call = self._new_call(args, kwargs)
            if call.pressure.cooling(call.model):
                call.prefer_ready(await resolver.resolve(resolver.user_id(), call.model))
            return call

        @contextmanager
        def _resolved(
            self, credential: ModelCredential, upstream: Any, *, model: str, asynchronous: bool
        ) -> Iterator[Any]:
            prefix = "async_" if asynchronous else ""
            with meter(credential, model) as receive:
                yield self.model_copy(
                    update={
                        "_receive_usage": receive,
                        "model_name": model,
                        "openai_api_key": credential.api_key,
                        "openai_api_base": credential.base_url,
                        f"root_{prefix}client": upstream,
                        f"{prefix}client": upstream.chat.completions,
                    }
                )

        def _generate(self, *args: Any, **kwargs: Any) -> Any:
            call = self._sync_call(args, kwargs)
            while True:
                call.wait()
                credential = resolver.resolve_sync(call.model)
                with (
                    call.attempt(),
                    OpenAI(**call.options(credential)) as upstream,
                    self._resolved(
                        credential, upstream, model=call.model, asynchronous=False
                    ) as resolved,
                ):
                    return super(CredentialModel, resolved)._generate(*args, **kwargs)

        def _stream(self, *args: Any, **kwargs: Any) -> Iterator[Any]:
            call = self._sync_call(args, kwargs)
            while True:
                call.wait()
                credential = resolver.resolve_sync(call.model)
                with (
                    call.attempt(),
                    OpenAI(**call.options(credential)) as upstream,
                    self._resolved(
                        credential, upstream, model=call.model, asynchronous=False
                    ) as resolved,
                ):
                    for chunk in super(CredentialModel, resolved)._stream(*args, **kwargs):
                        call.emitted = True
                        yield chunk
                    return

        async def _agenerate(self, *args: Any, **kwargs: Any) -> Any:
            call = await self._async_call(args, kwargs)
            while True:
                await call.await_slot()
                credential = await resolver.resolve(resolver.user_id(), call.model)
                with call.attempt():
                    async with AsyncOpenAI(**call.options(credential)) as upstream:
                        with self._resolved(
                            credential, upstream, model=call.model, asynchronous=True
                        ) as resolved:
                            return await super(CredentialModel, resolved)._agenerate(
                                *args, **kwargs
                            )

        async def _astream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
            call = await self._async_call(args, kwargs)
            while True:
                await call.await_slot()
                credential = await resolver.resolve(resolver.user_id(), call.model)
                with call.attempt():
                    async with AsyncOpenAI(**call.options(credential)) as upstream:
                        with self._resolved(
                            credential, upstream, model=call.model, asynchronous=True
                        ) as resolved:
                            async for chunk in super(CredentialModel, resolved)._astream(
                                *args, **kwargs
                            ):
                                call.emitted = True
                                yield chunk
                            return

    # model_construct avoids rebuilding SDK clients. No credential is stored here.
    instance = CredentialModel.model_construct(
        _fields_set=set(original.model_fields_set), **original.__dict__
    )
    # Harness stamps modality, reasoning and token-limit metadata outside the
    # Pydantic field schema. model_construct otherwise drops these attributes.
    instance.__dict__.update(original.__dict__)
    return instance


class CompanyChatModelFactory(ChatModelFactory):
    def __init__(
        self, parent: ChatModelFactory, resolver: CompanyCredentialResolver, **kwargs: Any
    ) -> None:
        super().__init__(parent.provider_configs(), **kwargs)
        self.parent = parent
        self.resolver = resolver
        self.expert = str(getattr(kwargs.get("agent_config"), "name", "")).removeprefix("agent_")

    def get_chat_model(self, model_ref: str, *, max_retries: int | None = None) -> Any:
        current = {provider.id: provider for provider in self.parent.provider_configs()}
        for provider_id in set(current) | set(self._providers):
            if current.get(provider_id) != self._providers.get(provider_id):
                self.clear_provider_cache(provider_id)
        self._providers = current
        return super().get_chat_model(model_ref, max_retries=max_retries)

    def _build(self, provider: Any, model: Any, *, max_retries: int | None = None) -> Any:
        original = super()._build(provider, model, max_retries=max_retries)
        # The desktop handles documents locally. Delegated filesystem tools
        # inherit the model profile, not the main expert's document middleware.
        # Unknown capabilities otherwise default to accepting raw PDF bytes.
        original.profile = {**(original.profile or {}), "pdf_inputs": False}
        key = getattr(original, "openai_api_key", None)
        if isinstance(key, SecretStr):
            key = key.get_secret_value()
        return (
            credential_model(original, self.resolver, self.expert)
            if key == COMPANY_CREDENTIAL_MARKER
            else original
        )


class CompanyHarnessManager(HarnessAgentManager):
    def __init__(self, *, services: SharedServices, **kwargs: Any) -> None:
        self._company_factory_scope: ContextVar[ChatModelFactory | None] = ContextVar(
            "company_registration_factory", default=None
        )
        self._company_parent_factory: ChatModelFactory | None = None
        super().__init__(**kwargs)
        self.company_services = services
        self.company_pressure = ModelPressure()
        self.company_loop = asyncio.get_running_loop()

    @property
    def _shared_factory(self) -> ChatModelFactory | None:
        return self._company_factory_scope.get() or self._company_parent_factory

    @_shared_factory.setter
    def _shared_factory(self, value: ChatModelFactory | None) -> None:
        self._company_parent_factory = value

    def _register_agent(self, config: Any, **kwargs: Any) -> Any:
        parent = self._shared_factory
        if parent is None:
            return super()._register_agent(config, **kwargs)
        metadata = kwargs.get("metadata") or {}
        resolver = CompanyCredentialResolver(
            self.company_services, self.company_loop, metadata.get("user_id"), self.company_pressure
        )
        scoped = CompanyChatModelFactory(parent, resolver, agent_config=config)
        token = self._company_factory_scope.set(scoped)
        try:
            # The runtime initially builds AUTO routing before it knows this
            # registration's owner. Backups need the same resolver as the primary.
            if getattr(config, "middleware", None):
                config = replace(
                    config,
                    middleware=[
                        item.with_model_factory(scoped.get_chat_model)
                        if isinstance(item, SafeModelFailoverMiddleware)
                        else item
                        for item in config.middleware
                    ],
                )
            entry = super()._register_agent(config, **kwargs)
            entry.agent._owns_model_factory = True
            return entry
        except BaseException:
            scoped.close()
            raise
        finally:
            self._company_factory_scope.reset(token)
