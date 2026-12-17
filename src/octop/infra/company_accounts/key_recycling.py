"""Optional company-authority timer. One pass; no network or DB mutations at import."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib
import json
import logging
import os
import secrets
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx
from cryptography.fernet import Fernet

from octop.infra.company_accounts.models import CompanyCatalog, CompanyModels
from octop.infra.company_accounts.sls_usage import Anchor, AuditReader, LogSource
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.company_key_lifecycle import key_fingerprint
from octop.infra.db.repos.company_key_recycling import Candidate, RecycleRepo
from octop.infra.db.repos.secrets import SecretRepo
from octop.infra.db.repos.settings import SettingsRepo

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


def _ledger(
    repo: RecycleRepo, reader: AuditReader, key_id: str, now: int, *, advance: bool
) -> AuditReader:
    """Roll a verified daily total before SLS retention expires; freeze it during release."""
    source = reader.source
    original = source.keys[key_id]
    if not original.managed_only:
        raise ValueError("unmanaged_key")
    single = source.model_copy(update={"keys": {key_id: original}})
    name = "company:key-ledger:" + key_fingerprint(single.model_dump())
    settings = SettingsRepo(repo.db)
    data = json.loads(settings.get(name) or "{}")
    anchor = Anchor.model_validate(data["anchor"]) if data else original
    if anchor.tokens < original.tokens or anchor.since < original.since or not anchor.managed_only:
        raise ValueError("review_invalid_anchor")
    current = AuditReader(single.model_copy(update={"keys": {key_id: anchor}}), reader.client)
    # Use only settled days. Two reads of the same fixed interval must agree.
    if advance and now - anchor.since >= 2 * 86400:
        end = anchor.since + 86400
        sample = current.read(key_id, now, until=end)
        if data.get("snapshot") != sample.snapshot:
            settings.set(
                name,
                json.dumps({"anchor": anchor.model_dump(), "snapshot": sample.snapshot, "at": now}),
            )
        elif now - data["at"] >= 300:
            advanced = Anchor(since=end, tokens=sample.total, managed_only=True)
            settings.set(name, json.dumps({"anchor": advanced.model_dump()}))
    return current


async def tick(
    repo: RecycleRepo,
    reader: AuditReader,
    key_id: str,
    probe: Callable[[Candidate, str], Awaitable[None]],
    *,
    clock: Callable[[], float] = time.time,
) -> str:
    """Only a successful probe and two complete, stable audit reads can free a key."""
    now = int(clock())
    job = repo.candidate(key_id, now)
    reader = _ledger(repo, reader, key_id, now, advance=job is None)
    source = reader.source
    if not job:
        return "idle"
    if job.key["workspace"] != source.workspace or job.key["region"] != "cn-beijing":
        raise ValueError("workspace_mismatch")
    catalog = CompanyCatalog.model_validate_json(job.catalog)
    identity = {
        "key": key_fingerprint(job.key),
        "catalog": hashlib.sha256(job.catalog.encode()).hexdigest(),
        "source": key_fingerprint(source.model_dump()),
    }
    if not job.state:
        # No paid probes while audit access is down or another worker has a claim.
        prior = reader.read(key_id, now)
        if prior.last_start_ms > job.last_allowed_start * 1000:
            raise ValueError("review_unexpected_usage")
        if prior.last_customer_ms > (now - 600) * 1000:
            return "settling"
        marker = "kxcz-" + secrets.token_hex(16)
        state = {**identity, "marker": marker, "started": now, "prior": prior.total}
        claimed = repo.save(job, state, now)
        await probe(job, marker)
        finished = int(clock())
        repo.save(claimed, {**state, "validated": finished}, finished)
        return "validated"

    state = json.loads(job.state)
    if any(state.get(k) != v for k, v in identity.items()):
        raise ValueError("review_changed_configuration")
    if "validated" not in state:
        raise ValueError("review_interrupted_validation")
    elapsed = now - state["validated"]
    if elapsed < 0 or elapsed > 900:
        raise ValueError("review_stale_validation")
    usage = reader.read(key_id, now, state["marker"])
    expected = 3 * sum(model.enabled for model in catalog.models)
    if usage.probes != expected:
        if elapsed >= 660:
            raise ValueError("review_audit_attribution")
        return "indexing"
    if (
        usage.customer_total < state["prior"]
        or usage.last_customer_ms > state["started"] * 1000
        or usage.last_start_ms > job.last_allowed_start * 1000
    ):
        raise ValueError("review_unexpected_usage")
    if state.get("snapshot") != usage.snapshot:
        repo.save(job, {**state, "snapshot": usage.snapshot, "observed": now}, now)
        return "observed"
    # The shared catalog validator requests 600s tokens. Keep another minute.
    if elapsed < 660 or now - state["observed"] < 300:
        return "settling"
    repo.release(
        job,
        now=int(clock()),
        final=usage.customer_total,
        baseline=usage.total,
        evidence={
            "snapshot": usage.snapshot,
            "requests": usage.probes,
            "catalog": catalog.version,
            "observed": state["observed"],
            "marker": state["marker"],
            "since": source.keys[key_id].since,
        },
    )
    return "available"


async def run(db: SqlitePool, reader: AuditReader) -> int:
    repo = RecycleRepo(db)

    async def probe(job: Candidate, marker: str) -> None:
        secret = SecretRepo(db).get("company:model-encryption")
        if not secret:
            raise ValueError("no_company_secret")
        await validate(job, marker, secret)

    failures = 0
    for key_id, anchor in reader.source.keys.items():
        if not anchor.managed_only:
            continue
        try:
            result = await tick(repo, reader, key_id, probe)
            if result != "idle":
                log.info("key_id=%s status=%s", key_id, result)
        except Exception as exc:
            # SDK exceptions can include headers, AKs, or entire log rows.
            reason = (
                str(exc)
                if type(exc) is ValueError
                and str(exc)
                in {
                    "review_changed_configuration",
                    "review_interrupted_validation",
                    "review_stale_validation",
                    "review_audit_attribution",
                    "review_unexpected_usage",
                    "review_invalid_anchor",
                    "unsettled_credential",
                    "usage_regression",
                    "audit_coverage_expired",
                    "audit_partial_query",
                    "audit_identity_mismatch",
                    "missing_audit_number",
                    "workspace_mismatch",
                    "audit_duplicate_conflict",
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
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--database", type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.ERROR)
    log.setLevel(logging.INFO)
    logging.getLogger("aliyun").setLevel(logging.CRITICAL + 1)
    try:
        source = LogSource.model_validate_json(args.config.read_bytes())
        client = importlib.import_module("aliyun.log").LogClient(
            "https://cn-beijing.log.aliyuncs.com",
            os.environ["ALIBABA_CLOUD_ACCESS_KEY_ID"],
            os.environ["ALIBABA_CLOUD_ACCESS_KEY_SECRET"],
            securityToken=os.environ.get("ALIBABA_CLOUD_SECURITY_TOKEN"),
        )
        reader = AuditReader(source, client)
        if not args.apply:
            for key_id, anchor in source.keys.items():
                if anchor.managed_only:
                    usage = reader.read(key_id, int(time.time()))
                    log.info(
                        "key_id=%s cumulative=%d last_request_ms=%d",
                        key_id,
                        usage.total,
                        usage.last_customer_ms,
                    )
            return 0
        if (
            os.getenv("OCTOP_COMPANY_AUTH_MODE") != "authority"
            or not args.database
            or not args.database.is_file()
        ):
            raise ValueError("authority_only")
        db = SqlitePool(args.database)
        try:
            return asyncio.run(run(db, reader))
        finally:
            db.close()
    except Exception as exc:
        log.error("recycle job stopped (%s)", type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
