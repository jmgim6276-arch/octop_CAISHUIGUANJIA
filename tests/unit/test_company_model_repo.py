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
