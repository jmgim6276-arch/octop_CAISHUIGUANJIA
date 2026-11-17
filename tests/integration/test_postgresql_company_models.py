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
