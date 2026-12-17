"""Per-invocation company credentials, including synchronous memory workers.

The harness currently exposes no factory argument on manager registration. Keep
that compatibility seam here, using a context-local factory during registration
so parallel compilation workers never exchange their agents' owners.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Iterator
from contextvars import ContextVar
from dataclasses import replace
from typing import Any

from octop_harness import HarnessAgentManager
from octop_harness.llm.factory import ChatModelFactory
from openai import AsyncOpenAI, OpenAI
from pydantic import SecretStr

from octop.infra.agents.middleware.model_failover import SafeModelFailoverMiddleware
from octop.infra.agents.middleware.token_quota import configurable_user_id
from octop.infra.agents.providers.company_throttle import CompanyCall, ModelPressure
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


def credential_model(original: Any, resolver: CompanyCredentialResolver) -> Any:
    """Preserve harness serialization; resolve secrets only around an actual call."""
    base = type(original)

    class CredentialModel(base):  # type: ignore[misc, valid-type]
        def _resolved(
            self, credential: ModelCredential, upstream: Any, *, asynchronous: bool
        ) -> Any:
            prefix = "async_" if asynchronous else ""
            return self.model_copy(
                update={
                    "openai_api_key": credential.api_key,
                    "openai_api_base": credential.base_url,
                    f"root_{prefix}client": upstream,
                    f"{prefix}client": upstream.chat.completions,
                }
            )

        def _generate(self, *args: Any, **kwargs: Any) -> Any:
            call = CompanyCall(self.model_name, resolver.pressure)
            while True:
                if delay := call.delay():
                    time.sleep(delay)
                credential = resolver.resolve_sync(self.model_name)
                try:
                    with OpenAI(**call.options(credential)) as upstream:
                        resolved = self._resolved(credential, upstream, asynchronous=False)
                        return super(CredentialModel, resolved)._generate(*args, **kwargs)
                except Exception as exc:
                    call.failed(exc)

        def _stream(self, *args: Any, **kwargs: Any) -> Iterator[Any]:
            call = CompanyCall(self.model_name, resolver.pressure)
            while True:
                if delay := call.delay():
                    time.sleep(delay)
                credential = resolver.resolve_sync(self.model_name)
                try:
                    with OpenAI(**call.options(credential)) as upstream:
                        resolved = self._resolved(credential, upstream, asynchronous=False)
                        for chunk in super(CredentialModel, resolved)._stream(*args, **kwargs):
                            call.emitted = True
                            yield chunk
                        return
                except Exception as exc:
                    call.failed(exc)

        async def _agenerate(self, *args: Any, **kwargs: Any) -> Any:
            call = CompanyCall(self.model_name, resolver.pressure)
            while True:
                if delay := call.delay():
                    await asyncio.sleep(delay)
                credential = await resolver.resolve(resolver.user_id(), self.model_name)
                try:
                    async with AsyncOpenAI(**call.options(credential)) as upstream:
                        resolved = self._resolved(credential, upstream, asynchronous=True)
                        return await super(CredentialModel, resolved)._agenerate(*args, **kwargs)
                except Exception as exc:
                    call.failed(exc)

        async def _astream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
            call = CompanyCall(self.model_name, resolver.pressure)
            while True:
                if delay := call.delay():
                    await asyncio.sleep(delay)
                credential = await resolver.resolve(resolver.user_id(), self.model_name)
                try:
                    async with AsyncOpenAI(**call.options(credential)) as upstream:
                        resolved = self._resolved(credential, upstream, asynchronous=True)
                        async for chunk in super(CredentialModel, resolved)._astream(
                            *args, **kwargs
                        ):
                            call.emitted = True
                            yield chunk
                        return
                except Exception as exc:
                    call.failed(exc)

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

    def get_chat_model(self, model_ref: str, *, max_retries: int | None = None) -> Any:
        current = {provider.id: provider for provider in self.parent.provider_configs()}
        for provider_id in set(current) | set(self._providers):
            if current.get(provider_id) != self._providers.get(provider_id):
                self.clear_provider_cache(provider_id)
        self._providers = current
        return super().get_chat_model(model_ref, max_retries=max_retries)

    def _build(self, provider: Any, model: Any, *, max_retries: int | None = None) -> Any:
        original = super()._build(provider, model, max_retries=max_retries)
        key = getattr(original, "openai_api_key", None)
        if isinstance(key, SecretStr):
            key = key.get_secret_value()
        return (
            credential_model(original, self.resolver)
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
