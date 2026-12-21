"""Optional company-authority timer. One pass; no network or DB mutations at import."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import secrets
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx
from cryptography.fernet import Fernet
from pydantic import BaseModel, ConfigDict, Field

from octop.infra.company_accounts.models import CompanyCatalog, CompanyModels
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.company_key_lifecycle import key_fingerprint
from octop.infra.db.repos.company_key_recycling import Candidate, RecycleRepo
from octop.infra.db.repos.secrets import SecretRepo

log = logging.getLogger("company.key.recycling")


async def validate(job: Candidate, marker: str, secret: bytes) -> None:
    catalog = CompanyCatalog.model_validate_json(job.catalog)
    api_key = Fernet(secret).decrypt(job.key["encrypted_key"].encode()).decode()
    async with httpx.AsyncClient(
        headers={"X-DashScope-Custom-Data": marker},
        trust_env=False,
        follow_redirects=False,
    ) as client:
        await CompanyModels._validate_key_models(
            catalog,
            workspace=job.key["workspace"],
            region=job.key["region"],
            api_key=api_key,
            client=client,
        )


class ManagedKeys(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    workspace: str = Field(pattern=r"^[A-Za-z0-9-]{1,63}$")
    # Explicit opt-in only, for keys never shared outside this authority.
    managed_only: dict[str, bool] = Field(min_length=1)
    approved_legacy_bindings: list[str] = Field(default_factory=list)


async def tick(
    repo: RecycleRepo,
    key_id: str,
    probe: Callable[[Candidate, str], Awaitable[None]],
    *,
    clock: Callable[[], float] = time.time,
    workspace: str | None = None,
) -> str:
    now = int(clock())
    job = repo.candidate(key_id, now)
    if not job:
        return "idle"
    if workspace is not None and (
        job.key["workspace"] != workspace or job.key["region"] != "cn-beijing"
    ):
        raise ValueError("workspace_mismatch")
    identity = {
        "key": key_fingerprint(job.key),
        "catalog": job.catalog,
        "archived": job.archived,
        "tokens": job.reported_tokens,
        "legacy_count": job.legacy_count,
    }
    if not job.state:
        claimed = repo.save(job, identity, now)
        await probe(job, "kxcz-" + secrets.token_hex(16))
        finished = int(clock())
        repo.save(claimed, {**identity, "validated": finished}, finished)
        return "validated"
    state = json.loads(job.state)
    if any(state.get(k) != v for k, v in identity.items()):
        raise ValueError("review_changed_configuration")
    if "validated" not in state:
        raise ValueError("review_interrupted_validation")
    elapsed = now - state["validated"]
    if elapsed < 0 or elapsed > 900:
        raise ValueError("review_stale_validation")
    # The standard model validator requests 600s credentials.
    if elapsed < 660:
        return "settling"
    repo.release(job, now=now)
    return "available"


async def run(db: SqlitePool, config: ManagedKeys, *, apply: bool = False) -> int:
    repo = RecycleRepo(db, approved_legacy_bindings=config.approved_legacy_bindings)

    async def probe(job: Candidate, marker: str) -> None:
        secret = SecretRepo(db).get("company:model-encryption")
        if not secret:
            raise ValueError("no_company_secret")
        await validate(job, marker, secret)

    failures = 0
    for key_id, managed in config.managed_only.items():
        if not managed:
            continue
        try:
            if apply:
                result = await tick(repo, key_id, probe, workspace=config.workspace)
            else:
                job = repo.candidate(key_id, int(time.time()))
                if job and (
                    job.key["workspace"] != config.workspace or job.key["region"] != "cn-beijing"
                ):
                    raise ValueError("workspace_mismatch")
                result = "candidate" if job else "idle"
            if result != "idle":
                log.info("key_id=%s status=%s", key_id, result)
        except Exception as exc:
            reason = (
                str(exc)
                if type(exc) is ValueError
                and str(exc)
                in {
                    "review_changed_configuration",
                    "review_interrupted_validation",
                    "review_stale_validation",
                    "unreported_usage",
                    "workspace_mismatch",
                    "unsettled_credential",
                    "no_company_secret",
                }
                else type(exc).__name__
            )
            log.error("key_id=%s status=held reason=%s", key_id, reason)
            failures += 1
    return int(failures > 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.ERROR)
    log.setLevel(logging.INFO)
    try:
        config = ManagedKeys.model_validate_json(args.config.read_bytes())
        if os.getenv("OCTOP_COMPANY_AUTH_MODE") != "authority" or not args.database.is_file():
            raise ValueError("authority_only")
        db = SqlitePool(args.database)
        try:
            return asyncio.run(run(db, config, apply=args.apply))
        finally:
            db.close()
    except Exception as exc:
        log.error("recycle job stopped (%s)", type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
