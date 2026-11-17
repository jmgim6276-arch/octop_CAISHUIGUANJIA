"""Company model operator controls and authenticated desktop bootstrap."""

from __future__ import annotations

from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field, SecretStr

from octop.api.deps import current_user, get_server
from octop.api.routers.company_accounts import bearer, service
from octop.infra.company_accounts.models import CompanyCatalog, CompanyModels
from octop.infra.company_accounts.service import CompanyAccounts
from octop.infra.errors import ErrorCode, OctopError

router = APIRouter()


def model_service(accounts: CompanyAccounts = Depends(service)) -> CompanyModels:
    return CompanyModels(accounts)


class KeyDraft(BaseModel):
    key_id: str = Field(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9_.-]+$")
    workspace: str = Field(min_length=1, max_length=63, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]*$")
    region: Literal["cn-beijing", "ap-southeast-1", "us-east-1", "cn-hongkong"] = "cn-beijing"
    description: str = Field(default="", max_length=300)
    api_key: SecretStr = Field(repr=False)


class KeyMetadata(BaseModel):
    key_id: str
    workspace: str
    region: str
    description: str
    enabled: int
    account_id: str | None
    created_at: int
    updated_at: int


class ModelRelease(BaseModel):
    version: str
    validated_at: int


class ModelOverview(BaseModel):
    keys: list[KeyMetadata]
    catalog: CompanyCatalog | None
    releases: list[ModelRelease]


class GrantOut(BaseModel):
    account_id: str
    phase: Literal["trial", "paid"]
    token_allowance: int
    starts_at: int
    expires_at: int
    first_purchase_at: int | None
    enabled: int


class AccountModelStatus(BaseModel):
    account_id: str
    key_id: str | None
    key_enabled: bool
    grant: GrantOut | None


class EnabledBody(BaseModel):
    enabled: bool


class GrantUpdate(EnabledBody):
    token_allowance: int = Field(
        ge=0, le=10**15, description="Operator-managed total allowance, not remaining balance."
    )


class ModelConfiguration(BaseModel):
    catalog: CompanyCatalog
    base_url: str
    usage_scope: Literal["local_device"]
    phase: Literal["trial", "paid"]
    token_allowance: int
    allowance_expires_at: int


class ModelCredential(ModelConfiguration):
    api_key: str = Field(
        repr=False, description="Short-lived upstream credential; never the permanent key."
    )
    expires_at: int


class ClientModelStatus(BaseModel):
    status: str
    configuration: ModelConfiguration | None


@router.get(
    "/company-models/client",
    response_model=ClientModelStatus,
    summary="Company model availability and public catalog for the current desktop member",
)
async def client_status(
    response: Response, actor: Any = Depends(current_user), server: Any = Depends(get_server)
) -> Any:
    from octop.infra.company_accounts.client import client_for

    client = client_for(server)
    if client is None:
        raise OctopError(ErrorCode.NOT_FOUND, "company client required")
    response.headers["Cache-Control"] = "no-store"
    if await client.models.refresh(actor.id) and server.app_runtime:
        server.app_runtime.agent_registry.sync_company_model_catalog()
    return client.models.status(actor.id)


@router.get(
    "/company-models",
    response_model=ModelOverview,
    summary="Company model keys and published catalog",
)
async def overview(
    actor: Any = Depends(current_user), svc: CompanyModels = Depends(model_service)
) -> Any:
    return svc.overview(actor)


@router.post(
    "/company-models/keys",
    status_code=204,
    summary="Validate and encrypt a permanent key on the company server",
)
async def add_key(
    body: KeyDraft, actor: Any = Depends(current_user), svc: CompanyModels = Depends(model_service)
) -> Response:
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
        await svc.add_validated_key(
            actor,
            key_id=body.key_id,
            workspace=body.workspace,
            region=body.region,
            description=body.description,
            api_key=body.api_key.get_secret_value(),
            client=client,
        )
    return Response(status_code=204)


@router.patch(
    "/company-models/keys/{key_id}",
    status_code=204,
    summary="Enable or stop company credential issuance for a key",
)
async def enable_key(
    key_id: str,
    body: EnabledBody,
    actor: Any = Depends(current_user),
    svc: CompanyModels = Depends(model_service),
) -> Response:
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
        await svc.set_key_enabled(actor, key_id, body.enabled, client=client)
    return Response(status_code=204)


@router.post(
    "/company-models/catalog",
    status_code=204,
    summary="Test enabled models against every enabled key and publish an immutable catalog",
)
async def publish(
    body: CompanyCatalog,
    actor: Any = Depends(current_user),
    svc: CompanyModels = Depends(model_service),
) -> Response:
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
        await svc.publish_catalog(actor, body, client=client)
    return Response(status_code=204)


@router.post(
    "/company-models/catalog/{version}/restore",
    status_code=204,
    summary="Revalidate and restore a previous model catalog",
)
async def restore(
    version: str, actor: Any = Depends(current_user), svc: CompanyModels = Depends(model_service)
) -> Response:
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
        await svc.restore_catalog(actor, version, client=client)
    return Response(status_code=204)


@router.get(
    "/company-models/accounts/{account_id}",
    response_model=AccountModelStatus,
    summary="Customer key binding and manually managed allowance",
)
async def account_status(
    account_id: str, actor: Any = Depends(current_user), svc: CompanyModels = Depends(model_service)
) -> Any:
    return svc.account_status(actor, account_id)


@router.post(
    "/company-models/accounts/{account_id}",
    response_model=AccountModelStatus,
    summary="Prepare one stable key and a one-time allowance for a customer",
)
async def prepare_account(
    account_id: str, actor: Any = Depends(current_user), svc: CompanyModels = Depends(model_service)
) -> Any:
    return svc.configure_account(actor, account_id)


@router.patch(
    "/company-models/accounts/{account_id}",
    status_code=204,
    summary="Manually adjust a customer model allowance or stop issuance",
)
async def grant_update(
    account_id: str,
    body: GrantUpdate,
    actor: Any = Depends(current_user),
    svc: CompanyModels = Depends(model_service),
) -> Response:
    svc.update_grant(actor, account_id, **body.model_dump())
    return Response(status_code=204)


@router.post(
    "/company-auth/models",
    response_model=ModelConfiguration,
    summary="Bootstrap company models using a revocable device session",
)
async def configuration(
    response: Response, token: str = Depends(bearer), svc: CompanyModels = Depends(model_service)
) -> Any:
    response.headers["Cache-Control"] = "no-store"
    return svc.configuration(token)


@router.post(
    "/company-auth/model-credentials",
    response_model=ModelCredential,
    summary="Issue a short-lived model credential within customer authorization",
)
async def credentials(
    response: Response, token: str = Depends(bearer), svc: CompanyModels = Depends(model_service)
) -> Any:
    response.headers["Cache-Control"] = "no-store"
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
        return await svc.credentials(token, client=client)
