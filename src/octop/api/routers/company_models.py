"""Company model operator controls and authenticated desktop bootstrap."""

from __future__ import annotations

from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, SecretStr

from octop.api.deps import current_user, get_server
from octop.api.routers.company_accounts import bearer, service
from octop.infra.company_accounts.model_quotas import QuotaResult, lookup_quota
from octop.infra.company_accounts.models import CompanyCatalog, CompanyModels
from octop.infra.company_accounts.service import CompanyAccounts
from octop.infra.db.repos.company_usage import CompanyUsageRepo, Report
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


class MatchedMember(BaseModel):
    username: str
    masked_phone: str | None = None


class KeyMetadata(BaseModel):
    matched_members: list[MatchedMember] = Field(default_factory=list)
    key_id: str
    workspace: str
    region: str
    description: str
    enabled: int
    account_id: str | None
    customer_name: str | None
    owner_username: str | None
    ownership_status: Literal["unassigned", "bound", "unresolved"]
    lifecycle: Literal["available", "bound", "pending_retirement", "quarantined", "retired"]
    created_at: int
    updated_at: int


class ModelRelease(BaseModel):
    version: str
    validated_at: int


class KeyPage(BaseModel):
    keys: list[KeyMetadata]
    total: int
    offset: int
    limit: int


@router.get(
    "/company-models/keys",
    response_model=KeyPage,
    summary="Search and page operator key ownership metadata",
)
async def key_page(
    search: str = Query("", max_length=200),
    lifecycle: Literal["available", "bound", "pending_retirement", "quarantined", "retired"]
    | None = None,
    account_id: str | None = Query(None, max_length=128),
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
    actor: Any = Depends(current_user),
    svc: CompanyModels = Depends(model_service),
) -> Any:
    return svc.key_page(
        actor, search=search, lifecycle=lifecycle, account_id=account_id, offset=offset, limit=limit
    )


class KeySearch(BaseModel):
    search: str = Field(max_length=200)
    lifecycle: (
        Literal["available", "bound", "pending_retirement", "quarantined", "retired"] | None
    ) = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)


@router.post("/company-models/keys/search", response_model=KeyPage)
async def search_keys(
    body: KeySearch, actor: Any = Depends(current_user), svc: CompanyModels = Depends(model_service)
) -> Any:
    return svc.key_page(actor, **body.model_dump())


class KeyBindingMetadata(BaseModel):
    reported_tokens: int | None = None
    binding_id: str
    key_id: str
    account_id: str
    customer_name: str
    owner_username: str | None
    bound_at: int | None
    imported: int
    usage_baseline: int | None
    final_usage: int | None
    closed_at: int | None
    closed_by: str | None
    closure_note: str | None


class KeyRemarkSnapshot(BaseModel):
    account_id: str = Field(max_length=128)
    binding_id: str = Field(max_length=128)
    customer_name: str = Field(max_length=300)
    owner_username: str = Field(max_length=300)


class KeyRemarkStatus(KeyRemarkSnapshot):
    suggested_remark: str
    confirmed: bool
    confirmed_at: int | None
    confirmed_by: str | None


@router.get(
    "/company-models/keys/{key_id}/remark",
    response_model=KeyRemarkStatus,
    summary="Suggested cloud remark and current manual matching evidence",
)
async def key_remark(
    key_id: str, actor: Any = Depends(current_user), svc: CompanyModels = Depends(model_service)
) -> Any:
    return svc.key_remark(actor, key_id)


@router.post(
    "/company-models/keys/{key_id}/remark",
    status_code=204,
    summary="Confirm manual cloud remark matching against the current customer snapshot",
)
async def confirm_key_remark(
    key_id: str,
    body: KeyRemarkSnapshot,
    actor: Any = Depends(current_user),
    svc: CompanyModels = Depends(model_service),
) -> Response:
    svc.confirm_key_remark(actor, key_id, body.model_dump())
    return Response(status_code=204)


class PendingIssuance(BaseModel):
    request_id: str
    started_at: int


class IssuanceReconciliation(BaseModel):
    request_ids: list[str] = Field(min_length=1, max_length=1000)
    latest_possible_expiry: int = Field(ge=0)
    workers_stopped: bool
    upstream_stopped: bool
    note: str = Field(min_length=20, max_length=2000)


@router.get(
    "/company-models/keys/{key_id}/pending-issuance",
    response_model=list[PendingIssuance],
    summary="List interrupted issuance candidates for operator reconciliation",
)
async def pending_issuance(
    key_id: str, actor: Any = Depends(current_user), svc: CompanyModels = Depends(model_service)
) -> Any:
    return svc.pending_issuance(actor, key_id)


@router.post(
    "/company-models/keys/{key_id}/reconcile-issuance",
    status_code=204,
    summary="Record manual expiry evidence after stopping interrupted issuing workers",
)
async def reconcile_issuance(
    key_id: str,
    body: IssuanceReconciliation,
    actor: Any = Depends(current_user),
    svc: CompanyModels = Depends(model_service),
) -> Response:
    svc.reconcile_interrupted_issuance(actor, key_id, **body.model_dump())
    return Response(status_code=204)


class KeyRetirementBody(BaseModel):
    final_usage: int = Field(ge=0, le=10**15)
    cutoff_at: int = Field(
        ge=0, description="UTC usage reconciliation cutoff, after credential safety window"
    )
    upstream_stopped: bool = Field(description="Operator confirms stopping this key in Aliyun")
    requests_reconciled: bool = Field(
        description="Operator confirms in-flight and delayed usage reconciled"
    )
    note: str = Field(min_length=1, max_length=1000)


class KeyReuseCheck(BaseModel):
    check_id: str
    validated_at: int
    expires_at: int


class KeyReuseBody(BaseModel):
    check_id: str = Field(min_length=1, max_length=128)
    usage_baseline: int = Field(ge=0, le=10**15)
    measured_at: int = Field(
        ge=0, description="UTC time of usage reconciliation after model validation"
    )
    all_credentials_expired: bool
    note: str = Field(min_length=1, max_length=1000)


@router.post(
    "/company-models/keys/{key_id}/validate-reuse",
    response_model=KeyReuseCheck,
    summary="Validate a retired key against current models before manually reconciling its usage",
)
async def validate_key_reuse(
    key_id: str, actor: Any = Depends(current_user), svc: CompanyModels = Depends(model_service)
) -> Any:
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
        return await svc.validate_reuse(actor, key_id, client=client)


@router.post(
    "/company-models/keys/{key_id}/reuse",
    status_code=204,
    summary="Return a validated retired key to the pool with a reconciled usage baseline",
)
async def reuse_key(
    key_id: str,
    body: KeyReuseBody,
    actor: Any = Depends(current_user),
    svc: CompanyModels = Depends(model_service),
) -> Response:
    svc.reuse_key(actor, key_id, **body.model_dump())
    return Response(status_code=204)


@router.get(
    "/company-models/keys/{key_id}/history",
    response_model=list[KeyBindingMetadata],
    summary="Operator-only historical key assignments and usage boundaries",
)
async def key_history(
    key_id: str, actor: Any = Depends(current_user), svc: CompanyModels = Depends(model_service)
) -> Any:
    return svc.key_history(actor, key_id)


@router.post(
    "/company-models/keys/{key_id}/retire",
    status_code=204,
    summary="Retire and unbind a reconciled key; does not stop the Aliyun key automatically",
)
async def retire_key(
    key_id: str,
    body: KeyRetirementBody,
    actor: Any = Depends(current_user),
    svc: CompanyModels = Depends(model_service),
) -> Response:
    svc.retire_key(actor, key_id, **body.model_dump())
    return Response(status_code=204)


class ModelOverview(BaseModel):
    keys: list[KeyMetadata]
    catalog: CompanyCatalog | None
    releases: list[ModelRelease]


class GrantOut(BaseModel):
    reconciliation_required: int = 0
    reconciliation_ceiling: int | None = None
    account_id: str
    phase: Literal["trial", "paid"]
    token_allowance: int
    starts_at: int
    expires_at: int
    first_purchase_at: int | None
    enabled: int


class AccountModelStatus(BaseModel):
    reported_usage: dict[str, Any]
    account_id: str
    key_id: str | None
    key_enabled: bool
    grant: GrantOut | None


class EnabledBody(BaseModel):
    enabled: bool


class GrantUpdate(EnabledBody):
    reconciliation_note: str = Field(default="", max_length=2000)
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
    usage_ticket: str | None = Field(default=None, repr=False)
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
    actor: Any = Depends(current_user),
    svc: CompanyModels = Depends(model_service),
    include_keys: bool = True,
) -> Any:
    return svc.overview(actor, include_keys=include_keys)


@router.get(
    "/company-models/quotas",
    response_model=QuotaResult,
    summary="Read Beijing Model Studio rate limits for a published model (operator only)",
    description=(
        "Authority administrators only. Uses a dedicated server credential on demand. "
        "The status reports lookup failures without forwarding provider errors. "
        "Returns configured limits, not consumption, balances or remaining tokens."
    ),
)
async def quotas(
    response: Response,
    model: str = Query(min_length=1, max_length=160, description="Exact published model ID"),
    actor: Any = Depends(current_user),
    svc: CompanyModels = Depends(model_service),
) -> QuotaResult:
    response.headers["Cache-Control"] = "no-store"
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
        return await lookup_quota(svc, actor, model, client=client)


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


class CredentialOptions(BaseModel):
    report_usage: bool = False


@router.post(
    "/company-auth/model-usage",
    summary="Accept idempotent usage for one issuance with its upload-only receipt",
)
async def report_model_usage(
    body: Report, token: str = Depends(bearer), svc: CompanyModels = Depends(model_service)
) -> dict[str, bool]:
    import time

    try:
        CompanyUsageRepo(svc.services.db).accept(token, body, now=int(time.time()))
    except ValueError:
        raise OctopError(ErrorCode.AUTH_FAILED, "company usage report rejected") from None
    return {"accepted": True}


@router.post(
    "/company-auth/model-credentials",
    response_model=ModelCredential,
    summary="Issue a short-lived model credential within customer authorization",
)
async def credentials(
    response: Response,
    token: str = Depends(bearer),
    svc: CompanyModels = Depends(model_service),
    body: CredentialOptions | None = None,
) -> Any:
    response.headers["Cache-Control"] = "no-store"
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
        return await svc.credentials(
            token, client=client, report_usage=bool(body and body.report_usage)
        )
