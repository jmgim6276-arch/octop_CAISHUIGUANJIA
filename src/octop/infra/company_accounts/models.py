"""Company-controlled model configuration and short-lived customer credentials."""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any, Literal

import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, Field, model_validator

from octop.infra.agents.providers.bailian_limits import catalog_limits
from octop.infra.company_accounts.model_tokens import (
    TokenIssueError,
    issue_temporary_credential,
    workspace_origin,
)
from octop.infra.company_accounts.model_validation import validate_tool_roundtrip
from octop.infra.company_accounts.phone_verification import PhoneVerification
from octop.infra.company_accounts.service import CompanyAccounts
from octop.infra.company_accounts.sms import SmsError, normalize_phone
from octop.infra.db.repos.company_usage import CompanyUsageRepo
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User
from octop.infra.utils.ulid import new_ulid


class CompanyModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9_.:/-]+$")
    name: str = Field(min_length=1, max_length=160)
    enabled: bool = True
    replacement: str | None = None
    input: list[Literal["text", "image"]] = Field(default=["text"])


class CompanyCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    default_model: str
    models: list[CompanyModel] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def consistent_models(self) -> CompanyCatalog:
        ids = {model.id for model in self.models}
        enabled = {model.id for model in self.models if model.enabled}
        if len(ids) != len(self.models) or self.default_model not in enabled:
            raise ValueError("unique models and an enabled default are required")
        for model in self.models:
            if model.replacement is not None and (
                model.replacement not in enabled or model.replacement == model.id
            ):
                raise ValueError("replacement must name a different enabled model")
        return self


class CompanyModels:
    def __init__(self, accounts: CompanyAccounts) -> None:
        self.accounts = accounts
        self.services = accounts.services
        self.repo = self.services.company_model_repo

    def _cipher(self) -> Fernet:
        return Fernet(
            self.services.secret_repo.get_or_create("company:model-encryption", Fernet.generate_key)
        )

    def add_key(
        self,
        actor: User,
        *,
        key_id: str,
        workspace: str,
        region: str,
        description: str,
        api_key: str,
        expected_catalog: str | None = None,
    ) -> None:
        self.accounts.require_operator(actor)
        try:
            workspace_origin(workspace, region)
        except ValueError:
            raise OctopError(
                ErrorCode.COMPANY_MODEL_CONFIG_INVALID, "invalid model workspace"
            ) from None
        if not key_id.strip() or not api_key.startswith("sk-") or any(c.isspace() for c in api_key):
            raise OctopError(ErrorCode.COMPANY_MODEL_CONFIG_INVALID, "invalid model key")
        self.repo.add_key(
            key_id=key_id,
            workspace=workspace,
            region=region,
            description=description,
            encrypted_key=self._cipher().encrypt(api_key.encode()).decode(),
            expected_catalog=expected_catalog,
        )
        self.services.audit_repo.write(
            actor=actor.username, action="company.model.key.add", target=key_id
        )

    def keys(self, actor: User) -> list[dict[str, Any]]:
        self.accounts.require_operator(actor)
        return self.repo.keys()

    async def set_key_enabled(
        self, actor: User, key_id: str, enabled: bool, *, client: httpx.AsyncClient
    ) -> None:
        """Only controls new company-issued credentials; operator handles Aliyun separately."""
        self.accounts.require_operator(actor)
        key = self.repo.key(key_id)
        if key is None:
            raise OctopError(ErrorCode.NOT_FOUND, "model key missing")
        current = self.repo.catalog()
        if enabled and current:
            try:
                secret = self._cipher().decrypt(key["encrypted_key"].encode()).decode()
            except InvalidToken:
                raise OctopError(
                    ErrorCode.COMPANY_MODEL_UNAVAILABLE, "model key unavailable"
                ) from None
            await self._validate_key_models(
                CompanyCatalog.model_validate_json(current["payload_json"]),
                workspace=key["workspace"],
                region=key["region"],
                api_key=secret,
                client=client,
            )
        try:
            self.repo.set_key_enabled(
                key_id,
                enabled,
                expected_catalog=(current["version"] if current else "") if enabled else None,
            )
        except ValueError:
            raise OctopError(
                ErrorCode.COMPANY_MODEL_CONFIG_INVALID, "catalog changed during validation"
            ) from None
        self.services.audit_repo.write(
            actor=actor.username,
            action="company.model.key.enable" if enabled else "company.model.key.disable",
            target=key_id,
        )

    def prepare_account(self, account_id: str) -> None:
        """Idempotent customer bootstrap; never allocate per member or installation."""
        self.accounts.require_authority()
        account = self.accounts.active_account(account_id)
        self.repo.allocate(account_id)
        trial = bool(account["trial_expires_at"] and not account["activated_at"])
        self.repo.open_grant(
            account_id,
            phase="trial" if trial else "paid",
            token_allowance=1000000 if trial else 5000000,
            starts_at=account["created_at"]
            if trial
            else (account["activated_at"] or account["created_at"]),
            expires_at=account["expires_at"],
        )

    def catalog(self) -> CompanyCatalog:
        row = self.repo.catalog()
        if not row:
            raise OctopError(
                ErrorCode.COMPANY_MODEL_UNAVAILABLE, "company model catalog unavailable"
            )
        return CompanyCatalog.model_validate_json(row["payload_json"])

    def overview(self, actor: User, *, include_keys: bool = True) -> dict[str, Any]:
        self.accounts.require_operator(actor)
        current = self.repo.catalog()
        catalog = json.loads(current["payload_json"]) if current else None
        return {
            "keys": self.repo.keys() if include_keys else [],
            "catalog": catalog,
            "model_limits": catalog_limits(model["id"] for model in catalog["models"])
            if catalog
            else {},
            "releases": [
                {"version": row["version"], "validated_at": row["validated_at"]}
                for row in self.repo.catalogs()
            ],
        }

    def key_remark(self, actor: User, key_id: str) -> dict[str, Any]:
        self.accounts.require_operator(actor)
        try:
            return self.repo.remark_status(key_id)
        except ValueError as exc:
            raise OctopError(ErrorCode.COMPANY_MODEL_CONFIG_INVALID, str(exc)) from None

    def confirm_key_remark(self, actor: User, key_id: str, snapshot: dict[str, str]) -> None:
        self.accounts.require_operator(actor)
        try:
            self.repo.confirm_remark(key_id, snapshot=snapshot, operator=actor.username)
        except ValueError as exc:
            raise OctopError(ErrorCode.COMPANY_MODEL_CONFIG_INVALID, str(exc)) from None

    def key_history(self, actor: User, key_id: str) -> list[dict[str, Any]]:
        self.accounts.require_operator(actor)
        if self.repo.key(key_id) is None:
            raise OctopError(ErrorCode.NOT_FOUND, "model key missing")
        return self.services.repos.company_key_lifecycle_repo.history(key_id)

    def key_page(
        self,
        actor: User,
        *,
        search: str = "",
        lifecycle: str | None = None,
        account_id: str | None = None,
        offset: int = 0,
        limit: int = 25,
    ) -> dict[str, Any]:
        self.accounts.require_operator(actor)
        try:
            phone = normalize_phone(search)
        except SmsError:
            phone = ""
        return self.repo.key_page(
            verified_phone_hash=PhoneVerification(self.services).phone_hash(phone)
            if phone
            else None,
            masked_phone=phone[:3] + "****" + phone[-4:] if phone else None,
            search=search,
            lifecycle=lifecycle,
            account_id=account_id,
            offset=offset,
            limit=limit,
        )

    def pending_issuance(self, actor: User, key_id: str) -> list[dict[str, Any]]:
        self.accounts.require_operator(actor)
        return self.services.repos.company_key_lifecycle_repo.pending_issuance(key_id)

    def reconcile_interrupted_issuance(
        self,
        actor: User,
        key_id: str,
        *,
        request_ids: list[str],
        latest_possible_expiry: int,
        workers_stopped: bool,
        upstream_stopped: bool,
        note: str,
    ) -> None:
        self.accounts.require_operator(actor)
        try:
            self.services.repos.company_key_lifecycle_repo.reconcile_interrupted_issuance(
                key_id,
                request_ids=request_ids,
                latest_possible_expiry=latest_possible_expiry,
                workers_stopped=workers_stopped,
                upstream_stopped=upstream_stopped,
                operator=actor.username,
                note=note,
                now=int(time.time()),
            )
        except ValueError as exc:
            raise OctopError(
                ErrorCode.COMPANY_MODEL_CONFIG_INVALID,
                "issuance reconciliation rejected",
                details={"reason": str(exc)},
            ) from None

    def retire_key(
        self,
        actor: User,
        key_id: str,
        *,
        final_usage: int,
        cutoff_at: int,
        upstream_stopped: bool,
        requests_reconciled: bool,
        note: str,
    ) -> None:
        self.accounts.require_operator(actor)
        try:
            self.services.repos.company_key_lifecycle_repo.retire(
                key_id,
                operator=actor.username,
                final_usage=final_usage,
                cutoff_at=cutoff_at,
                upstream_stopped=upstream_stopped,
                requests_reconciled=requests_reconciled,
                note=note,
                now=int(time.time()),
            )
        except ValueError as exc:
            raise OctopError(
                ErrorCode.COMPANY_MODEL_CONFIG_INVALID,
                "key retirement rejected",
                details={"reason": str(exc)},
            ) from None
        self.services.audit_repo.write(
            actor=actor.username,
            action="company.model.key.retire",
            target=key_id,
        )

    async def validate_reuse(
        self, actor: User, key_id: str, *, client: httpx.AsyncClient
    ) -> dict[str, Any]:
        self.accounts.require_operator(actor)
        key = self.repo.key(key_id)
        if not key or key["lifecycle"] != "retired" or key["account_id"] is not None:
            raise OctopError(ErrorCode.COMPANY_MODEL_CONFIG_INVALID, "retired key required")
        catalog = self.catalog()
        try:
            secret = self._cipher().decrypt(key["encrypted_key"].encode()).decode()
        except InvalidToken:
            raise OctopError(ErrorCode.COMPANY_MODEL_UNAVAILABLE, "model key unavailable") from None
        await self._validate_key_models(
            catalog,
            workspace=key["workspace"],
            region=key["region"],
            api_key=secret,
            client=client,
        )
        now = int(time.time())
        check_id = new_ulid()
        try:
            self.services.repos.company_key_lifecycle_repo.record_reuse_validation(
                check_id=check_id,
                key=key,
                catalog_version=catalog.version,
                operator=actor.username,
                now=now,
            )
        except ValueError as exc:
            raise OctopError(
                ErrorCode.COMPANY_MODEL_CONFIG_INVALID,
                "reuse validation changed",
                details={"reason": str(exc)},
            ) from None
        return {"check_id": check_id, "validated_at": now, "expires_at": now + 900}

    def reuse_key(
        self,
        actor: User,
        key_id: str,
        *,
        check_id: str,
        usage_baseline: int,
        measured_at: int,
        all_credentials_expired: bool,
        note: str,
    ) -> None:
        self.accounts.require_operator(actor)
        try:
            self.services.repos.company_key_lifecycle_repo.reuse(
                key_id,
                check_id=check_id,
                operator=actor.username,
                usage_baseline=usage_baseline,
                measured_at=measured_at,
                all_credentials_expired=all_credentials_expired,
                note=note,
                now=int(time.time()),
            )
        except ValueError as exc:
            raise OctopError(
                ErrorCode.COMPANY_MODEL_CONFIG_INVALID,
                "key reuse rejected",
                details={"reason": str(exc)},
            ) from None
        self.services.audit_repo.write(
            actor=actor.username, action="company.model.key.reuse", target=key_id
        )

    def account_status(self, actor: User, account_id: str) -> dict[str, Any]:
        self.accounts.require_operator(actor)
        if not self.accounts.repo.account(account_id):
            raise OctopError(ErrorCode.NOT_FOUND, "company account not found")
        key = self.repo.bound_key(account_id)
        return {
            "account_id": account_id,
            "key_id": key["key_id"] if key else None,
            "key_enabled": bool(key and key["enabled"] and key["lifecycle"] == "bound"),
            "grant": self.repo.grant(account_id),
            "reported_usage": CompanyUsageRepo(self.services.db).summary(account_id),
        }

    def configure_account(self, actor: User, account_id: str) -> dict[str, Any]:
        self.accounts.require_operator(actor)
        self.catalog()
        try:
            self.prepare_account(account_id)
        except ValueError:
            raise OctopError(
                ErrorCode.COMPANY_MODEL_UNAVAILABLE, "company key pool unavailable"
            ) from None
        self.services.audit_repo.write(
            actor=actor.username, action="company.model.account.prepare", target=account_id
        )
        return self.account_status(actor, account_id)

    def update_grant(
        self,
        actor: User,
        account_id: str,
        *,
        enabled: bool,
        token_allowance: int,
        reconciliation_note: str = "",
    ) -> None:
        self.accounts.require_operator(actor)
        if token_allowance < 0:
            raise OctopError(ErrorCode.COMPANY_MODEL_CONFIG_INVALID, "invalid model allowance")
        try:
            self.repo.update_grant(
                account_id,
                enabled=enabled,
                token_allowance=token_allowance,
                reconciliation_note=reconciliation_note,
            )
        except ValueError as exc:
            raise OctopError(ErrorCode.COMPANY_MODEL_CONFIG_INVALID, str(exc)) from None
        self.services.audit_repo.write(
            actor=actor.username,
            action="company.model.grant.update",
            target=account_id,
            payload=reconciliation_note.strip(),
        )

    @staticmethod
    async def _validate_key_models(
        catalog: CompanyCatalog,
        *,
        workspace: str,
        region: str,
        api_key: str,
        client: httpx.AsyncClient,
    ) -> None:
        if not any(m.id == catalog.default_model and "text" in m.input for m in catalog.models):
            raise OctopError(
                ErrorCode.COMPANY_MODEL_CONFIG_INVALID, "the default model must accept text"
            )
        checking = ""
        try:
            for model in catalog.models:
                if not model.enabled:
                    continue
                checking = model.id
                token = await issue_temporary_credential(
                    client,
                    workspace=workspace,
                    region=region,
                    mother_key=api_key,
                    entitlement_expires_at=time.time() + 900,
                    ttl_seconds=600,
                )
                response = await client.post(
                    workspace_origin(workspace, region) + "/compatible-mode/v1/chat/completions",
                    headers={"Authorization": "Bearer " + token.token},
                    json={
                        "model": model.id,
                        "messages": [{"role": "user", "content": "Reply OK only."}],
                        "max_tokens": 4096,
                        "stream": False,
                    },
                    follow_redirects=False,
                    timeout=120,
                )
                if response.status_code != 200:
                    raise ValueError("model check failed")
                payload = response.json()
                if not payload["choices"][0]["message"].get("content"):
                    raise ValueError("empty model check")
                await validate_tool_roundtrip(
                    client,
                    url=workspace_origin(workspace, region)
                    + "/compatible-mode/v1/chat/completions",
                    token=token.token,
                    model=model.id,
                )
        except (
            httpx.HTTPError,
            TokenIssueError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            TimeoutError,
            AttributeError,
        ):
            raise OctopError(
                ErrorCode.COMPANY_MODEL_UNAVAILABLE,
                "company model validation failed",
                details={"validation_model": checking},
            ) from None

    async def add_validated_key(
        self,
        actor: User,
        *,
        key_id: str,
        workspace: str,
        region: str,
        description: str,
        api_key: str,
        client: httpx.AsyncClient,
    ) -> None:
        self.accounts.require_operator(actor)
        current = self.repo.catalog()
        if current:
            await self._validate_key_models(
                CompanyCatalog.model_validate_json(current["payload_json"]),
                workspace=workspace,
                region=region,
                api_key=api_key,
                client=client,
            )
        try:
            self.add_key(
                actor,
                key_id=key_id,
                workspace=workspace,
                region=region,
                description=description,
                api_key=api_key,
                expected_catalog=current["version"] if current else "",
            )
        except Exception as exc:
            if (
                isinstance(exc, (ValueError, sqlite3.IntegrityError))
                or getattr(exc, "sqlstate", None) == "23505"
            ):
                raise OctopError(
                    ErrorCode.COMPANY_MODEL_CONFIG_INVALID,
                    "catalog changed or duplicate model key ID",
                ) from None
            raise

    async def publish_catalog(
        self,
        actor: User,
        catalog: CompanyCatalog,
        *,
        client: httpx.AsyncClient,
    ) -> None:
        self.accounts.require_operator(actor)
        keys = self.repo.validation_keys()
        if not keys:
            raise OctopError(
                ErrorCode.COMPANY_MODEL_UNAVAILABLE, "no enabled keys for model validation"
            )
        for key in keys:
            try:
                secret = self._cipher().decrypt(key["encrypted_key"].encode()).decode()
            except InvalidToken:
                raise OctopError(
                    ErrorCode.COMPANY_MODEL_UNAVAILABLE, "model key unavailable"
                ) from None
            await self._validate_key_models(
                catalog,
                workspace=key["workspace"],
                region=key["region"],
                api_key=secret,
                client=client,
            )
        try:
            self.repo.publish(
                catalog.version,
                catalog.model_dump_json(),
                validated_at=int(time.time()),
                expected_keys=keys,
            )
        except Exception as exc:
            if (
                isinstance(exc, (ValueError, sqlite3.IntegrityError))
                or getattr(exc, "sqlstate", None) == "23505"
            ):
                raise OctopError(
                    ErrorCode.COMPANY_MODEL_CONFIG_INVALID, "catalog changed or version exists"
                ) from None
            raise
        self.services.audit_repo.write(
            actor=actor.username, action="company.model.catalog.publish", target=catalog.version
        )

    async def restore_catalog(
        self, actor: User, version: str, *, client: httpx.AsyncClient
    ) -> None:
        self.accounts.require_operator(actor)
        row = next((row for row in self.repo.catalogs() if row["version"] == version), None)
        if row is None:
            raise OctopError(ErrorCode.NOT_FOUND, "model catalog missing")
        catalog = CompanyCatalog.model_validate_json(row["payload_json"])
        keys = self.repo.validation_keys()
        if not keys:
            raise OctopError(ErrorCode.COMPANY_MODEL_UNAVAILABLE, "no model keys available")
        for key in keys:
            try:
                secret = self._cipher().decrypt(key["encrypted_key"].encode()).decode()
            except InvalidToken:
                raise OctopError(
                    ErrorCode.COMPANY_MODEL_UNAVAILABLE, "model key unavailable"
                ) from None
            await self._validate_key_models(
                catalog,
                workspace=key["workspace"],
                region=key["region"],
                api_key=secret,
                client=client,
            )
        try:
            self.repo.activate_catalog(version, expected_keys=keys)
        except ValueError:
            raise OctopError(
                ErrorCode.COMPANY_MODEL_CONFIG_INVALID, "keys changed during validation"
            ) from None
        self.services.audit_repo.write(
            actor=actor.username, action="company.model.catalog.restore", target=version
        )

    def _eligible(self, session: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        identity = self.accounts.inspect(session)
        key = self.repo.bound_key(identity["account_id"])
        grant = self.repo.grant(identity["account_id"])
        if (
            not key
            or not key["enabled"]
            or key["lifecycle"] != "bound"
            or not grant
            or not grant["enabled"]
            or grant["token_allowance"] <= 0
        ):
            raise OctopError(ErrorCode.COMPANY_MODEL_UNAVAILABLE, "company models disabled")
        return identity, key, grant

    def configuration(self, session: str) -> dict[str, Any]:
        identity = self.accounts.inspect(session)
        catalog = self.catalog()
        try:
            self.prepare_account(identity["account_id"])
        except ValueError:
            raise OctopError(
                ErrorCode.COMPANY_MODEL_UNAVAILABLE, "company key pool unavailable"
            ) from None
        _, key, grant = self._eligible(session)
        if grant["expires_at"] <= time.time():
            raise OctopError(ErrorCode.COMPANY_MODEL_UNAVAILABLE, "company model grant expired")
        return {
            "catalog": json.loads(catalog.model_dump_json()),
            "model_limits": catalog_limits(model.id for model in catalog.models),
            "base_url": workspace_origin(key["workspace"], key["region"]) + "/compatible-mode/v1",
            "usage_scope": "local_device",
            "phase": grant["phase"],
            "token_allowance": grant["token_allowance"],
            "allowance_expires_at": grant["expires_at"],
        }

    async def credentials(
        self, session: str, *, client: httpx.AsyncClient, report_usage: bool = False
    ) -> dict[str, Any]:
        self.configuration(session)
        identity, key, grant = self._eligible(session)
        catalog = self.catalog()
        deadline = min(identity["expires_at"], identity["session_expires_at"], grant["expires_at"])
        # The live Beijing endpoint returned ~60s for a requested 30s. Do not
        # promise sub-minute authority expiry or issue an unsafe late credential.
        if deadline - time.time() < 65:
            raise OctopError(
                ErrorCode.COMPANY_MODEL_UNAVAILABLE, "company model entitlement expires soon"
            )
        lifecycle = self.services.repos.company_key_lifecycle_repo
        request_id = new_ulid()
        try:
            lifecycle.begin_issuance(
                key["key_id"], identity["account_id"], request_id, now=int(time.time())
            )
        except ValueError:
            raise OctopError(ErrorCode.COMPANY_MODEL_UNAVAILABLE, "model key is retiring") from None
        issued_expiry: int | None = None
        try:
            mother = self._cipher().decrypt(key["encrypted_key"].encode()).decode()
            temporary = await issue_temporary_credential(
                client,
                workspace=key["workspace"],
                region=key["region"],
                mother_key=mother,
                entitlement_expires_at=deadline,
            )
            issued_expiry = temporary.expires_at
        except (InvalidToken, TokenIssueError):
            raise OctopError(
                ErrorCode.COMPANY_MODEL_UNAVAILABLE, "temporary model credential unavailable"
            ) from None
        finally:
            lifecycle.finish_issuance(request_id, issued_expiry, now=int(time.time()))
        # A stop, password reset, catalog publication or grant change during the
        # upstream call must prevent delivery. Issued upstream tokens are not revocable.
        new_identity, new_key, new_grant = self._eligible(session)
        if (
            new_identity != identity
            or new_key != key
            or new_grant != grant
            or self.catalog() != catalog
        ):
            raise OctopError(
                ErrorCode.COMPANY_MODEL_UNAVAILABLE, "company model configuration changed"
            )
        if temporary.expires_at <= time.time():
            raise OctopError(
                ErrorCode.COMPANY_MODEL_UNAVAILABLE, "temporary model credential expired"
            )
        receipt = None
        if report_usage:
            try:
                receipt = CompanyUsageRepo(self.services.db).issue(
                    request_id,
                    identity,
                    grant,
                    [m.id for m in catalog.models if m.enabled],
                    now=int(time.time()),
                )
            except ValueError:
                raise OctopError(
                    ErrorCode.COMPANY_MODEL_UNAVAILABLE, "company model assignment changed"
                ) from None
        return {
            "catalog": json.loads(catalog.model_dump_json()),
            "model_limits": catalog_limits(model.id for model in catalog.models),
            "base_url": workspace_origin(key["workspace"], key["region"]) + "/compatible-mode/v1",
            "api_key": temporary.token,
            "usage_ticket": receipt,
            "expires_at": temporary.expires_at,
            "usage_scope": "local_device",
            "phase": grant["phase"],
            "token_allowance": grant["token_allowance"],
            "allowance_expires_at": grant["expires_at"],
        }
