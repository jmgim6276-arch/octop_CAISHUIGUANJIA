from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle


@pytest.fixture
def repo(tmp_path):
    db = SqlitePool(tmp_path / "test.db")
    run_migrations(db)
    with db.transaction() as c:
        for account in ("a", "b", "c"):
            c.execute(
                "INSERT INTO company_accounts(account_id,name,expires_at,created_at,updated_at) VALUES (?,?,9999,1,1)",
                (account, account),
            )
    yield RepoBundle.from_pool(db).company_model_repo
    db.close()


def test_atomic_allocation_is_stable_per_customer_and_private(repo):
    for key in ("one", "two"):
        repo.add_key(
            key_id=key,
            workspace="ws-test",
            region="cn-beijing",
            description=key,
            encrypted_key="encrypted-private-material",
        )
    with ThreadPoolExecutor(max_workers=4) as workers:
        results = list(workers.map(repo.allocate, ("a", "a", "b", "b")))
    assert results[0] == results[1]
    assert results[2] == results[3]
    assert results[0] != results[2]
    with pytest.raises(ValueError, match="key_pool_empty"):
        repo.allocate("c")
    assert repo.bound_key("c") is None
    assert "encrypted_key" not in repo.keys()[0]
    assert "private" not in repr(repo.keys())
    repo.set_key_enabled(results[0], False)
    assert repo.allocate("a") == results[0]  # disabling never silently reallocates
    assert repo.bound_key("a")["enabled"] == 0


def test_key_ownership_distinguishes_duplicate_names_and_tracks_owner_changes(repo):
    with repo.db.transaction() as c:
        c.execute("UPDATE company_accounts SET name='Same company' WHERE account_id IN ('a','b')")
        for uid, account, username in ((101, "a", "alice"), (102, "b", "bob")):
            c.execute(
                "INSERT INTO users(id,username,password_hash,role,display_name,disabled,created_at) "
                "VALUES (?,?, 'secret-hash','user','Private display',0,1)",
                (uid, username),
            )
            c.execute(
                "INSERT INTO company_members(member_id,account_id,user_id,kind,seat,created_at) "
                "VALUES (?,?,?,'owner',1,1)",
                (account, account, uid),
            )
    for key in ("one", "two", "free"):
        repo.add_key(
            key_id=key,
            workspace="ws-test",
            region="cn-beijing",
            description="same note",
            encrypted_key="private-secret",
        )
    repo.allocate("a")
    repo.allocate("b")
    rows = repo.keys()
    assert [(r["account_id"], r["customer_name"], r["owner_username"]) for r in rows] == [
        ("a", "Same company", "alice"),
        ("b", "Same company", "bob"),
        (None, None, None),
    ]
    assert [r["ownership_status"] for r in rows] == ["bound", "bound", "unassigned"]
    assert "private-secret" not in repr(rows)
    assert "secret-hash" not in repr(rows)
    from octop.api.routers.company_models import KeyMetadata

    public = KeyMetadata.model_validate(rows[0]).model_dump()
    assert public["customer_name"] == "Same company"
    assert public["owner_username"] == "alice"
    assert public["ownership_status"] == "bound"
    with repo.db.transaction() as c:
        c.execute("UPDATE company_accounts SET name='Renamed' WHERE account_id='a'")
        c.execute("UPDATE users SET username='alice-renamed' WHERE id=101")
    assert repo.keys()[0]["customer_name"] == "Renamed"
    assert repo.keys()[0]["owner_username"] == "alice-renamed"


def test_missing_customer_binding_is_not_reported_as_free(repo):
    repo.add_key(
        key_id="orphan",
        workspace="ws-test",
        region="cn-beijing",
        description="legacy import",
        encrypted_key="private-secret",
    )
    # Simulate a legacy import with a dangling reference; normal writes enforce FK integrity.
    with repo.db.connect() as c:
        c.execute("PRAGMA foreign_keys=OFF")
        try:
            c.execute("UPDATE company_model_keys SET account_id='missing' WHERE key_id='orphan'")
            c.commit()
        finally:
            c.execute("PRAGMA foreign_keys=ON")
    row = repo.keys()[0]
    assert row["account_id"] == "missing"
    assert row["ownership_status"] == "unresolved"
    assert row["customer_name"] is None
    with pytest.raises(ValueError, match="key_pool_empty"):
        repo.allocate("a")


@pytest.mark.parametrize("lifecycle", ["pending_retirement", "quarantined", "retired"])
def test_enabling_key_does_not_release_it_for_allocation(repo, lifecycle):
    repo.add_key(
        key_id="held",
        workspace="ws-test",
        region="cn-beijing",
        description="held",
        encrypted_key="private-secret",
    )
    with repo.db.transaction() as c:
        c.execute("UPDATE company_model_keys SET lifecycle=?,enabled=0", (lifecycle,))
    repo.set_key_enabled("held", True)
    assert repo.key("held")["lifecycle"] == lifecycle
    with pytest.raises(ValueError, match="key_pool_empty"):
        repo.allocate("a")


def test_trial_first_purchase_and_renewal_do_not_regrant(repo):
    repo.open_grant("a", phase="trial", token_allowance=1000000, starts_at=100, expires_at=200)
    repo.open_grant("a", phase="trial", token_allowance=1000000, starts_at=150, expires_at=250)
    assert repo.grant("a")["expires_at"] == 200
    repo.open_grant("a", phase="paid", token_allowance=5000000, starts_at=170, expires_at=900)
    paid = repo.grant("a")
    assert paid["starts_at"] == 170
    assert paid["token_allowance"] == 5000000
    assert paid["first_purchase_at"] == 170
    repo.open_grant("a", phase="paid", token_allowance=5000000, starts_at=800, expires_at=1900)
    assert repo.grant("a") == paid
    repo.update_grant("a", enabled=False, token_allowance=5000000)
    assert repo.grant("a")["enabled"] == 0
    repo.open_grant("a", phase="paid", token_allowance=5000000, starts_at=850, expires_at=1900)
    assert repo.grant("a")["enabled"] == 0


def test_catalog_versions_immutable_and_rollback_validated_only(repo):
    repo.publish("v1", '{"models":["one"]}', validated_at=100)
    repo.publish("v2", '{"models":["two"]}', validated_at=200)
    with pytest.raises(sqlite3.IntegrityError):
        repo.publish("v1", '{"models":["changed"]}', validated_at=300)
    assert repo.catalog()["version"] == "v2"
    repo.activate_catalog("v1")
    assert repo.catalog()["payload_json"] == '{"models":["one"]}'
    with pytest.raises(ValueError, match="catalog_missing"):
        repo.activate_catalog("unknown")
    assert repo.catalog()["version"] == "v1"


@pytest.mark.parametrize("change", ["add", "disable"])
@pytest.mark.parametrize("operation", ["publish", "restore"])
def test_catalog_commit_rejects_changed_key_snapshot(repo, change, operation):
    repo.add_key(
        key_id="one",
        workspace="ws-test",
        region="cn-beijing",
        description="one",
        encrypted_key="encrypted-one",
    )
    repo.publish("v1", '{"models":["one"]}', validated_at=100)
    repo.publish("v2", '{"models":["two"]}', validated_at=200)
    validated_keys = repo.validation_keys()
    if change == "add":
        repo.add_key(
            key_id="two",
            workspace="ws-test",
            region="cn-beijing",
            description="two",
            encrypted_key="encrypted-two",
        )
    else:
        repo.set_key_enabled("one", False)
    with pytest.raises(ValueError, match="keys_changed_during_validation"):
        if operation == "publish":
            repo.publish("v3", "{}", validated_at=300, expected_keys=validated_keys)
        else:
            repo.activate_catalog("v1", expected_keys=validated_keys)
    assert repo.catalog()["version"] == "v2"
    assert {row["version"] for row in repo.catalogs()} == {"v1", "v2"}
    repo.activate_catalog("v1", expected_keys=repo.validation_keys())
    assert repo.catalog()["version"] == "v1"


@pytest.mark.parametrize("operation", ["add", "enable"])
@pytest.mark.parametrize("initial_version", ["", "v1"])
def test_key_admission_rejects_catalog_changed_after_validation(repo, operation, initial_version):
    repo.add_key(
        key_id="one",
        workspace="ws-test",
        region="cn-beijing",
        description="one",
        encrypted_key="encrypted-one",
    )
    repo.set_key_enabled("one", False)
    if initial_version:
        repo.publish(initial_version, "{}", validated_at=100)
    repo.publish("v2", "{}", validated_at=200)
    with pytest.raises(ValueError, match="catalog_changed_during_validation"):
        if operation == "add":
            repo.add_key(
                key_id="two",
                workspace="ws-test",
                region="cn-beijing",
                description="two",
                encrypted_key="encrypted-two",
                expected_catalog=initial_version,
            )
        else:
            repo.set_key_enabled("one", True, expected_catalog=initial_version)
    assert repo.key("two") is None
    assert repo.key("one")["enabled"] == 0
    repo.set_key_enabled("one", True, expected_catalog="v2")
    assert repo.key("one")["enabled"] == 1


def test_key_retirement_preserves_history_and_observes_credential_window(repo, monkeypatch):
    from octop.infra.db.repos.company_key_lifecycle import CompanyKeyLifecycleRepo

    lifecycle = CompanyKeyLifecycleRepo(repo.db)
    monkeypatch.setattr("octop.infra.db.repos.company_models.now_ts", lambda: 1)
    repo.add_key(
        key_id="retiring",
        workspace="ws-test",
        region="cn-beijing",
        description="QA",
        encrypted_key="secret",
    )
    repo.allocate("a")
    first = lifecycle.history("retiring")[0]
    assert first["account_id"] == "a"
    assert first["usage_baseline"] is None
    lifecycle.begin_issuance("retiring", "a", "request", now=100)
    with repo.db.transaction() as c:
        c.execute(
            "UPDATE company_model_keys SET lifecycle='pending_retirement' WHERE key_id='retiring'"
        )
    args = {
        "operator": "fictional-operator",
        "final_usage": 1234,
        "cutoff_at": 500,
        "upstream_stopped": True,
        "requests_reconciled": True,
        "note": "Cloud stopped; final usage verified",
        "now": 500,
    }
    with pytest.raises(ValueError, match="credential_request_pending"):
        lifecycle.retire("retiring", **args)
    lifecycle.finish_issuance("request", 600, now=101)
    with pytest.raises(ValueError, match="credential_safety_window_open"):
        lifecycle.retire("retiring", **args)
    args.update(cutoff_at=660, now=660)
    lifecycle.retire("retiring", **args)
    retired = repo.key("retiring")
    assert retired["account_id"] is None
    assert retired["lifecycle"] == "retired"
    history = lifecycle.history("retiring")
    assert len(history) == 1
    assert history[0]["account_id"] == "a"
    assert history[0]["final_usage"] == 1234
    assert history[0]["closed_by"] == "fictional-operator"
    repo.set_key_enabled("retiring", True)
    with pytest.raises(ValueError, match="key_pool_empty"):
        repo.allocate("b")
    with pytest.raises(ValueError, match="key_not_issuable"):
        lifecycle.begin_issuance("retiring", "a", "late-request", now=661)


def prepare_retired_key(repo):
    import time

    from octop.infra.db.repos.company_key_lifecycle import CompanyKeyLifecycleRepo

    now = int(time.time())
    lifecycle = CompanyKeyLifecycleRepo(repo.db)
    repo.add_key(
        key_id="reuse",
        workspace="ws-test",
        region="cn-beijing",
        description="QA",
        encrypted_key="fictional-secret",
    )
    repo.allocate("a")
    with repo.db.transaction() as c:
        c.execute(
            "UPDATE company_model_keys SET lifecycle='pending_retirement' WHERE key_id='reuse'"
        )
    lifecycle.retire(
        "reuse",
        operator="operator",
        final_usage=1000,
        cutoff_at=now + 1,
        upstream_stopped=True,
        requests_reconciled=True,
        note="reconciled",
        now=now + 1,
    )
    repo.publish("v1", "{}", validated_at=now)
    lifecycle.record_reuse_validation(
        check_id="check",
        key=repo.key("reuse"),
        catalog_version="v1",
        operator="operator",
        now=now + 2,
    )
    return lifecycle, now


def test_reuse_requires_post_validation_baseline_and_preserves_prior_usage(repo):
    lifecycle, now = prepare_retired_key(repo)
    args = {
        "check_id": "check",
        "operator": "operator",
        "usage_baseline": 1010,
        "measured_at": now + 1,
        "all_credentials_expired": True,
        "note": "Includes validation usage",
        "now": now + 3,
    }
    with pytest.raises(ValueError, match="measure_after_validation"):
        lifecycle.reuse("reuse", **args)
    args.update(measured_at=now + 3, usage_baseline=999)
    with pytest.raises(ValueError, match="baseline_invalid"):
        lifecycle.reuse("reuse", **args)
    args.update(usage_baseline=1010)
    lifecycle.reuse("reuse", **args)
    repo.allocate("b")
    history = lifecycle.history("reuse")
    assert len(history) == 2
    old = next(row for row in history if row["account_id"] == "a")
    new = next(row for row in history if row["account_id"] == "b")
    assert old["final_usage"] == 1000
    assert new["usage_baseline"] == 1010
    assert new["closed_at"] is None
    with pytest.raises(ValueError):
        lifecycle.reuse("reuse", **args)


@pytest.mark.parametrize("mutation", ["catalog", "key", "expired"])
def test_reuse_rejects_stale_validation(repo, mutation):
    lifecycle, now = prepare_retired_key(repo)
    if mutation == "catalog":
        repo.publish("v2", "{}", validated_at=now + 3)
    if mutation == "key":
        repo.set_key_enabled("reuse", True)
    with pytest.raises(ValueError, match="reuse_"):
        lifecycle.reuse(
            "reuse",
            check_id="check",
            operator="operator",
            usage_baseline=1010,
            measured_at=now + 3,
            all_credentials_expired=True,
            note="QA",
            now=now + 1000 if mutation == "expired" else now + 3,
        )
    assert repo.key("reuse")["lifecycle"] == "retired"


def test_key_page_filters_on_customer_identity_and_escapes_literal_search(repo):
    for key, description in [
        ("one", "100% complete"),
        ("two", "100 percent"),
        ("three", "under_score"),
    ]:
        repo.add_key(
            key_id=key,
            workspace="ws-test",
            region="cn-beijing",
            description=description,
            encrypted_key="hidden",
        )
    repo.allocate("a")
    with repo.db.transaction() as c:
        c.execute("UPDATE company_accounts SET name='中文客户' WHERE account_id='a'")
    assert repo.key_page(search="中文客户")["keys"][0]["key_id"] == "one"
    assert repo.key_page(search="%")["total"] == 1
    assert repo.key_page(search="_")["keys"][0]["key_id"] == "three"
    assert repo.key_page(search="' OR 1=1 --")["total"] == 0
    assert repo.key_page(account_id="a")["total"] == 1
    page = repo.key_page(lifecycle="available", limit=1, offset=1)
    assert page["total"] == 2
    assert [row["key_id"] for row in page["keys"]] == ["three"]
    assert "hidden" not in repr(page)
    assert repo.key_page(limit=1, offset=20)["keys"] == []
    with pytest.raises(ValueError):
        repo.key_page(limit=101)


def test_interrupted_issuance_recovery_requires_fenced_manual_evidence(repo):
    from octop.infra.db.repos.company_key_lifecycle import CompanyKeyLifecycleRepo

    lifecycle = CompanyKeyLifecycleRepo(repo.db)
    repo.add_key(
        key_id="interrupted",
        workspace="ws-test",
        region="cn-beijing",
        description="QA",
        encrypted_key="fictional",
    )
    repo.allocate("a")
    lifecycle.begin_issuance("interrupted", "a", "request-a", now=100)
    args = {
        "request_ids": ["request-a"],
        "latest_possible_expiry": 500,
        "workers_stopped": True,
        "upstream_stopped": True,
        "operator": "operator",
        "note": "Workers stopped and upstream expiry upper bound verified",
        "now": 560,
    }
    with pytest.raises(ValueError, match="key_not_retiring"):
        lifecycle.reconcile_interrupted_issuance("interrupted", **args)
    with repo.db.transaction() as c:
        c.execute(
            "UPDATE company_model_keys SET lifecycle='pending_retirement' WHERE key_id='interrupted'"
        )
    for override, error in [
        ({"workers_stopped": False}, "evidence_required"),
        ({"upstream_stopped": False}, "evidence_required"),
        ({"latest_possible_expiry": 501}, "safety_window"),
        ({"request_ids": ["missing"]}, "pending_requests_changed"),
        ({"latest_possible_expiry": 99}, "expiry_before_issuance"),
    ]:
        with pytest.raises(ValueError, match=error):
            lifecycle.reconcile_interrupted_issuance("interrupted", **(args | override))
        assert lifecycle.pending_issuance("interrupted") == [
            {"request_id": "request-a", "started_at": 100}
        ]
    lifecycle.reconcile_interrupted_issuance("interrupted", **args)
    assert lifecycle.pending_issuance("interrupted") == []
    lifecycle.finish_issuance("request-a", 999, now=561)
    with repo.db.connect() as c:
        row = c.execute(
            "SELECT * FROM company_key_credential_requests WHERE request_id='request-a'"
        ).fetchone()
        assert row["outcome"] == "unknown" and row["expires_at"] == 500
        audit = c.execute(
            "SELECT actor,payload FROM audit_log WHERE action='company.model.issuance.reconcile'"
        ).fetchone()
        assert audit["actor"] == "operator"
        assert "request-a" in audit["payload"] and args["note"] in audit["payload"]
    with pytest.raises(ValueError, match="pending_requests_changed"):
        lifecycle.reconcile_interrupted_issuance("interrupted", **args)
