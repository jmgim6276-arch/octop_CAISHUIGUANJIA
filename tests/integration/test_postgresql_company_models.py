"""Company model transactions against a dedicated disposable PostgreSQL database."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import pytest

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import PostgresPool
from octop.infra.db.services import RepoBundle
from tests.support.postgresql import requires_postgresql

pytestmark = [requires_postgresql, pytest.mark.postgresql]


@pytest.fixture
def model_repo():
    url = os.environ["OCTOP_TEST_DATABASE_URL"]
    # These tests own and reset this disposable database, never an application DB.
    assert urlparse(url).path == "/kxcz_model_test"
    pool = PostgresPool(url)
    try:
        with pool.connect() as conn:
            conn.execute("DROP SCHEMA public CASCADE")
            conn.execute("CREATE SCHEMA public")
            conn.execute("GRANT ALL ON SCHEMA public TO CURRENT_USER")
            conn.execute("COMMIT")
        run_migrations(pool)
        with pool.transaction() as conn:
            for name in ("one", "two", "three"):
                conn.execute(
                    "INSERT INTO company_accounts(account_id,name,expires_at,created_at,updated_at) "
                    "VALUES (?,?,9999999999,1,1)",
                    (name, name),
                )
        yield RepoBundle.from_pool(pool).company_model_repo
    finally:
        pool.close()


def test_pg_concurrent_customers_get_distinct_stable_keys(model_repo):
    for key in ("key-a", "key-b"):
        model_repo.add_key(
            key_id=key,
            workspace="ws-fiction",
            region="cn-beijing",
            description="PostgreSQL fixture",
            encrypted_key="fictional-encrypted-material",
        )
    with ThreadPoolExecutor(max_workers=4) as workers:
        assigned = list(workers.map(model_repo.allocate, ("one", "one", "two", "two")))
    assert assigned[0] == assigned[1]
    assert assigned[2] == assigned[3]
    assert assigned[0] != assigned[2]
    with pytest.raises(ValueError, match="key_pool_empty"):
        model_repo.allocate("three")
    assert model_repo.bound_key("three") is None
    public_keys = model_repo.keys()
    assert all("encrypted_key" not in key for key in public_keys)


def test_pg_repeated_preparation_keeps_custom_paid_allowance(model_repo):
    model_repo.open_grant(
        "one", phase="paid", token_allowance=5000000, starts_at=100, expires_at=1000
    )
    model_repo.update_grant("one", enabled=False, token_allowance=2345678)
    before = model_repo.grant("one")
    model_repo.open_grant(
        "one", phase="paid", token_allowance=5000000, starts_at=200, expires_at=2000
    )
    assert model_repo.grant("one") == before
    assert before["token_allowance"] == 2345678
    assert before["enabled"] == 0


async def test_pg_personal_business_export_preserves_owner_boundary(model_repo, tmp_path):
    import hashlib
    import json
    import zipfile
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from octop.infra.company_accounts.export_files import private_business_archive_files
    from octop.infra.company_accounts.personal_export import export_personal_records
    from octop.infra.db.repos.customers import CustomerRepo
    from octop.infra.db.repos.personal_export import PersonalExportRepo
    from octop.infra.utils.paths import PathLayout

    repos, _, ids, _ = _membership_scenario(model_repo)
    services = SimpleNamespace(db=model_repo.db, paths=PathLayout(tmp_path / "home"))
    business = CustomerRepo(model_repo.db)
    for name, uid in ids.items():
        business.create("customers", uid, {"name": f"{name}-private-customer"})
        data = f"{name}-private-file".encode()
        digest = hashlib.sha256(data).hexdigest()
        blob = f"{uid}/{digest}.pdf"
        path = services.paths.customers_dir / blob
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        business.create(
            "items",
            uid,
            {"blob": blob, "sha256": digest, "filename": "业务资料.pdf"},
            source_key=f"qa:{name}",
        )
    uid = ids["source"]
    files = private_business_archive_files(services, uid)
    assert len(files) == 1
    path = await export_personal_records(
        PersonalExportRepo(repos.company_account_repo.db),
        uid,
        AsyncMock(),
        output_dir=tmp_path / "exports",
        business_files=files,
    )
    with zipfile.ZipFile(path) as archive:
        records = archive.read("business-records.json").decode()
        assert "source-private-customer" in records
        assert "target-private-customer" not in records
        manifest = json.loads(archive.read("manifest.json"))
        assert archive.read(manifest["business_files"][0]["path"]) == b"source-private-file"


def _membership_scenario(model_repo):
    import time

    repos = RepoBundle.from_pool(model_repo.db)
    now = int(time.time())
    for name in ("source", "target"):
        repos.company_account_repo.provision(
            account_id=name,
            name=name,
            contact="",
            expires_at=now + 86400,
            username=name,
            password_hash="fictional",
            display_name=name,
            owner=True,
            trial=True,
            initial_grant=("trial", 1000),
        )
        model_repo.add_key(
            key_id="key-" + name,
            workspace="ws-fiction",
            region="cn-beijing",
            description="QA",
            encrypted_key="fictional",
        )
        model_repo.allocate(name)
    model_repo.publish("qa", "{}", validated_at=now)
    with model_repo.db.transaction() as c:
        ids = {row["username"]: row["id"] for row in c.execute("SELECT id,username FROM users")}
        c.execute(
            "UPDATE company_user_origins SET verified_phone_hash='phone-one' WHERE user_id=?",
            (ids["source"],),
        )
    membership = repos.company_membership_repo
    membership.create_invite(
        invite_id="invite",
        token_hash="token-digest",
        account_id="target",
        actor_user_id=ids["target"],
        phone_hash="phone-one",
        now=now,
    )
    return repos, membership, ids, now


def test_pg_transfer_exit_retirement_and_remaining_allowance(model_repo):
    repos, membership, ids, now = _membership_scenario(model_repo)
    member = repos.company_account_repo.member(ids["source"])
    session = repos.company_account_repo.issue_session(
        member["member_id"], "device", "QA", "hash", "credential", 1
    )
    before_expiry = repos.company_account_repo.account("source")["expires_at"]
    membership.accept_invite("token-digest", ids["source"], now=now)
    membership.transfer(
        None,
        ids["source"],
        invite_id="invite",
        archive_confirmed=True,
        offline_confirmed=True,
        now=now,
    )
    assert model_repo.bound_key("source")["lifecycle"] == "pending_retirement"
    with model_repo.db.connect() as c:
        assert (
            c.execute(
                "SELECT revoked_at FROM company_sessions WHERE session_id=?", (session,)
            ).fetchone()["revoked_at"]
            is not None
        )
    membership.exit_team(
        ids["source"], change_id="exit", expected_version=1, new_account_id="unused", now=now
    )
    assert model_repo.restoration_work_items() == {"source": "retire_old_key"}
    repos.company_key_lifecycle_repo.retire(
        "key-source",
        operator="operator",
        final_usage=123,
        cutoff_at=now + 1,
        upstream_stopped=True,
        requests_reconciled=True,
        note="Verified cloud usage",
        now=now + 1,
    )
    assert model_repo.restoration_work_items() == {"source": "allocate_key"}
    model_repo.add_key(
        key_id="replacement",
        workspace="ws-fiction",
        region="cn-beijing",
        description="QA",
        encrypted_key="fictional",
    )
    model_repo.allocate("source")
    with pytest.raises(ValueError, match="evidence_required"):
        model_repo.update_grant("source", enabled=True, token_allowance=100)
    model_repo.update_grant(
        "source",
        enabled=True,
        token_allowance=100,
        reconciliation_note="Verified remaining allowance from upstream final usage",
    )
    assert model_repo.restoration_work_items() == {}
    assert repos.company_account_repo.account("source")["expires_at"] == before_expiry
    assert repos.company_account_repo.member(ids["source"])["user_id"] == ids["source"]
    assert model_repo.grant("source")["token_allowance"] == 100
    assert repos.company_key_lifecycle_repo.history("key-source")[0]["final_usage"] == 123


def test_pg_cancel_and_resume_race_has_one_membership_outcome(model_repo):
    repos, membership, ids, now = _membership_scenario(model_repo)
    membership.accept_invite("token-digest", ids["source"], now=now)

    def change(cancel):
        try:
            if cancel:
                membership.cancel_accepted_invitation(ids["source"], "invite", now=now)
                return "revoked"
            return membership.transfer(
                None, ids["source"], invite_id="invite", archive_confirmed=True, now=now
            )["state"]
        except ValueError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(change, (True, False)))
    invite = membership.invite("token-digest")
    assert sorted(results) in (
        ["invitation_unavailable", "revoked"],
        ["completed", "invitation_unavailable"],
    )
    assert repos.company_account_repo.member(ids["source"])["account_id"] == (
        "target" if invite["state"] == "completed" else "source"
    )
    assert membership.pending_invitation(ids["source"]) is None


def test_pg_interrupted_issuance_and_concurrent_reuse_preserve_usage(model_repo):
    repos, membership, ids, now = _membership_scenario(model_repo)
    lifecycle = repos.company_key_lifecycle_repo
    lifecycle.begin_issuance("key-source", "source", "pending-request", now=now)
    membership.accept_invite("token-digest", ids["source"], now=now)
    membership.transfer("token-digest", ids["source"], archive_confirmed=True, now=now)
    retire = {
        "operator": "operator",
        "final_usage": 120,
        "cutoff_at": now + 70,
        "upstream_stopped": True,
        "requests_reconciled": True,
        "note": "Cloud usage checked after worker shutdown",
        "now": now + 70,
    }
    with pytest.raises(ValueError, match="credential_request_pending"):
        lifecycle.retire("key-source", **retire)
    recovery = {
        "request_ids": ["pending-request"],
        "latest_possible_expiry": now + 10,
        "workers_stopped": True,
        "upstream_stopped": True,
        "operator": "operator",
        "note": "Workers stopped and final credential expiry confirmed",
        "now": now + 70,
    }
    with pytest.raises(ValueError, match="pending_requests_changed"):
        lifecycle.reconcile_interrupted_issuance(
            "key-source", **(recovery | {"request_ids": ["stale-request"]})
        )
    lifecycle.reconcile_interrupted_issuance("key-source", **recovery)
    lifecycle.finish_issuance("pending-request", now + 999, now=now + 71)
    with model_repo.db.connect() as c:
        row = c.execute(
            "SELECT outcome,expires_at FROM company_key_credential_requests WHERE request_id=?",
            ("pending-request",),
        ).fetchone()
        assert row["outcome"] == "unknown" and row["expires_at"] == now + 10
    lifecycle.retire("key-source", **retire)
    lifecycle.record_reuse_validation(
        check_id="reuse-check",
        key=model_repo.key("key-source"),
        catalog_version="qa",
        operator="operator",
        now=now + 72,
    )

    def reuse(_):
        try:
            lifecycle.reuse(
                "key-source",
                check_id="reuse-check",
                operator="operator",
                usage_baseline=125,
                measured_at=now + 73,
                all_credentials_expired=True,
                note="Delayed usage reconciled after validation",
                now=now + 73,
            )
            return "reused"
        except ValueError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(reuse, (0, 1)))
    assert sorted(results) == ["reuse_retired_key_required", "reused"]
    assert model_repo.allocate("one") == "key-source"
    history = lifecycle.history("key-source")
    assert history[0]["account_id"] == "source" and history[0]["final_usage"] == 120
    assert history[1]["account_id"] == "one" and history[1]["usage_baseline"] == 125
