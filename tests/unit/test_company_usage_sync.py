import pytest

from tests.unit.test_company_membership import membership  # noqa: F401
from tests.unit.test_company_model_client import authority, connected_models  # noqa: F401


def test_late_report_stays_with_issuing_customer_and_deduplicates(membership):  # noqa: F811
    from octop.infra.db.repos.company_usage import CompanyUsageRepo, Report

    members, repos, ids = membership
    usage = CompanyUsageRepo(members.db)
    life = repos.company_key_lifecycle_repo
    life.begin_issuance("source", "source", "req", now=990)
    life.finish_issuance("req", 1051, now=991)
    ticket = usage.issue(
        "req",
        repos.company_account_repo.member(ids["source"]),
        repos.company_model_repo.grant("source"),
        ["model"],
        now=991,
    )
    members.accept_invite("digest", ids["source"], now=1001)
    members.transfer("digest", ids["source"], now=1002, archive_confirmed=True)
    payload = Report.model_validate(
        {
            "events": [
                {
                    "event_id": "a" * 32,
                    "model": "model",
                    "expert": "agent1",
                    "started": 995,
                    "input_tokens": 10,
                    "output_tokens": 13,
                }
            ],
            "final_count": 1,
        }
    )
    for _ in range(2):
        usage.accept(ticket, payload, now=1061)
    assert usage.summary("source")["tokens"] == 23
    assert usage.summary("source")["pending"] == 0
    assert usage.summary("target")["tokens"] == 0
    with pytest.raises(ValueError):
        usage.accept("wrong", payload, now=1061)
    payload.events[0].input_tokens = 100
    with pytest.raises(ValueError):
        usage.accept(ticket, payload, now=1061)


def test_crash_retry_is_idempotent_and_an_unresolved_call_cannot_seal(membership):  # noqa: F811
    from octop.infra.db.repos.company_usage_queue import UsageQueue

    db = membership[0].db
    queue = UsageQueue(db, "https://authority.invalid")
    queue.register("test-receipt", 2000)
    known = queue.start("test-receipt", "one", "agent-1", 1010)
    interrupted = queue.start("test-receipt", "one", "agent-1", 1020)
    queue.finish(known, {"input_tokens": 1, "output_tokens": 2, "total_tokens": 3})
    sent = queue.take(1100)
    assert len(sent.events) == 1
    assert set(sent.events[0]) == {
        "event_id",
        "model",
        "expert",
        "started",
        "input_tokens",
        "output_tokens",
    }
    assert UsageQueue(db, "https://wrong.invalid").take(1200) is None
    reopened = UsageQueue(db, "https://authority.invalid")
    retry = reopened.take(1200)
    assert retry == sent
    reopened.ack(retry)
    queue.ack(sent)
    assert reopened.take(2200) is None
    reopened.finish(interrupted, {"input_tokens": 10, "output_tokens": 11, "total_tokens": 21})
    next_delivery = reopened.take(2300)
    assert next_delivery.events[0]["event_id"] == interrupted
    reopened.ack(next_delivery)
    final = reopened.take(2301)
    assert final.final_count == 2 and final.events == []
    reopened.ack(final)
    assert reopened.take(2400) is None


def test_report_validation_rejects_extra_content_and_incomplete_receipts(membership):  # noqa: F811
    from octop.infra.db.repos.company_usage import CompanyUsageRepo, Report

    members, repos, ids = membership
    usage = CompanyUsageRepo(members.db)
    life = repos.company_key_lifecycle_repo
    life.begin_issuance("source", "source", "first", now=1010)
    life.finish_issuance("first", 1111, now=1011)
    ticket = usage.issue(
        "first",
        repos.company_account_repo.member(ids["source"]),
        repos.company_model_repo.grant("source"),
        ["model"],
        now=1011,
    )
    event = {
        "event_id": "d" * 32,
        "started": 1012,
        "model": "model",
        "expert": "abc",
        "input_tokens": 10,
        "output_tokens": 30,
    }
    for extra in (
        {"content": "hidden"},
        {"key_id": "target"},
        {"input_tokens": -1},
        {"started": False},
    ):
        with pytest.raises(ValueError):
            Report.model_validate({"events": [{**event, **extra}]})
    for count, now in ((1, 1100), (2, 1200)):
        with pytest.raises(ValueError):
            usage.accept(
                ticket, Report.model_validate({"events": [event], "final_count": count}), now=now
            )
    assert usage.summary("source")["tokens"] == 0
    assert usage.summary("source")["overdue"] == 1
    usage.accept(ticket, Report.model_validate({"events": [event], "final_count": 1}), now=1201)
    assert usage.summary("source")["tokens"] == 40
    assert usage.summary("source")["overdue"] == 0
    repos.company_model_repo.open_grant(
        "source", phase="paid", token_allowance=50000, starts_at=1210, expires_at=99999
    )
    assert usage.summary("source")["tokens"] == 0


def test_expired_receipt_is_erased_locally_but_never_submitted_as_zero(membership):  # noqa: F811
    from octop.infra.db.repos.company_usage_queue import UsageQueue

    queue = UsageQueue(membership[0].db, "https://example.invalid")
    queue.register("receipt", 200)
    queue.start("receipt", "one", "agent", 130)
    assert queue.take(30 * 86400 + 201) is None
    assert queue.pending_count() == 0


async def test_http_receipt_is_scoped_and_late_upload_survives_logout(connected_models):  # noqa: F811
    import httpx

    from octop.infra.db.repos.company_usage import CompanyUsageRepo

    remote, models, _ = connected_models
    user, ref = await remote.login("fiction-owner", "FictionalSecure617!")
    credential = await remote.models.credential(user.id)
    token = credential.usage_ticket.get_secret_value()
    assert token not in repr(credential)
    assert token not in credential.model_dump_json()
    account = models.repo.key("one")["account_id"]
    event = {
        "event_id": "f" * 32,
        "model": "one",
        "expert": "agent1",
        "started": credential.expires_at - 55,
        "input_tokens": 5,
        "output_tokens": 8,
    }
    await remote.logout(ref, user.id)
    async with httpx.AsyncClient(transport=remote.transport, base_url="http://qa") as client:
        path = "/api/company-auth/model-usage"
        body = {"events": [event]}
        headers = {"Authorization": "Bearer " + token}
        assert (await client.post(path, json=body)).status_code == 401
        assert (
            await client.post(path, json={"events": [{**event, "text": "dummy"}]}, headers=headers)
        ).status_code == 422
        assert (
            await client.post("/api/company-auth/model-credentials", headers=headers)
        ).status_code != 200
        for _ in range(2):
            assert (await client.post(path, json=body, headers=headers)).status_code == 200
        assert (
            await client.get("/api/company-models/accounts/" + account, headers=headers)
        ).status_code != 200
    assert CompanyUsageRepo(models.services.db).summary(account)["tokens"] == 13


def test_schema27_upgrade_snapshots_only_previously_expired_issuance(tmp_path, monkeypatch):
    import time

    from octop.infra.db import migrate
    from octop.infra.db.pool import SqlitePool
    from octop.infra.db.services import RepoBundle

    db = SqlitePool(tmp_path / "upgrade.db")
    try:
        discover = migrate._discover
        with monkeypatch.context() as scoped:
            scoped.setattr(
                migrate,
                "_discover",
                lambda dialect: [(n, p) for n, p in discover(dialect) if n <= 27],
            )
            migrate.run_migrations(db)
        models = RepoBundle.from_pool(db).company_model_repo
        models.add_key(
            key_id="k",
            workspace="ws-qa",
            region="cn-beijing",
            description="QA",
            encrypted_key="fake",
        )

        def insert(req, expiry):
            with db.transaction() as c:
                c.execute(
                    "INSERT INTO company_key_credential_requests (request_id,key_id,started_at,completed_at,expires_at,outcome) VALUES (?,'k',1,2,?,'issued')",
                    (req, expiry),
                )

        insert("past", 100)
        insert("active", int(time.time()) + 1800)
        migrate.run_migrations(db)
        insert("after", 150)
        migrate.run_migrations(db)
        with db.connect() as c:
            assert [
                r[0] for r in c.execute("SELECT request_id FROM company_usage_pre_upgrade")
            ] == ["past"]
        assert models.key("k")["enabled"] == 1
    finally:
        db.close()


async def test_usage_schema_and_operator_summary_are_separate_from_model_login(authority):  # noqa: F811
    import httpx

    from octop.infra.company_accounts.models import CompanyModels
    from tests.unit.test_company_accounts import app_for, provision

    svc, admin, server = authority
    account = await provision(svc, admin)
    app = app_for(server)
    schema = app.openapi()
    assert "post" in schema["paths"]["/api/company-auth/model-usage"]
    assert schema["components"]["schemas"]["Report"]["additionalProperties"] is False
    assert "reported_usage" in schema["components"]["schemas"]["AccountModelStatus"]["properties"]
    models = CompanyModels(svc)
    assert models.account_status(admin, account["account_id"])["reported_usage"]["tokens"] == 0
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://qa") as http:
        assert (
            await http.get("/api/company-models/accounts/" + account["account_id"])
        ).status_code == 401
