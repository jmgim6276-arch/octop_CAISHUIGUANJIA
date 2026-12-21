import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from octop.infra.company_accounts import key_recycling as worker
from octop.infra.db.repos.company_key_recycling import RecycleRepo
from octop.infra.db.repos.company_usage import CompanyUsageRepo, Report
from tests.unit.test_company_membership import membership  # noqa: F401


@pytest.fixture
def transfer(membership):  # noqa: F811
    members, repos, ids = membership
    with members.db.transaction() as c:
        c.execute("UPDATE company_key_bindings SET bound_at=500")
        c.execute(
            "UPDATE company_model_catalogs SET payload_json=?",
            (
                json.dumps(
                    {
                        "version": "v1",
                        "default_model": "model",
                        "models": [{"id": "model", "name": "test"}],
                    }
                ),
            ),
        )
    repo = RecycleRepo(members.db)
    probe = AsyncMock()

    async def step(t):
        return await worker.tick(repo, "source", probe, clock=lambda: t)

    def move():
        members.accept_invite("digest", ids["source"], now=1001)
        members.transfer("digest", ids["source"], now=1002, archive_confirmed=True)

    return SimpleNamespace(
        repo=repo,
        repos=repos,
        probe=probe,
        step=step,
        move=move,
        members=members,
        ids=ids,
        models=repos.company_model_repo,
    )


async def test_recycle_isolated_from_invitation_and_next_owner(transfer):
    t = transfer
    usage = CompanyUsageRepo(t.repo.db)
    life = t.repos.company_key_lifecycle_repo
    life.begin_issuance("source", "source", "req", now=990)
    life.finish_issuance("req", 1051, now=991)
    receipt = usage.issue(
        "req",
        t.repos.company_account_repo.member(t.ids["source"]),
        t.models.grant("source"),
        ["model"],
        now=991,
    )
    assert await t.step(2802) == "idle"
    t.move()
    assert await t.step(2801) == "idle"
    assert t.repos.company_account_repo.member(t.ids["source"])["account_id"] == "target"
    assert t.models.bound_key("target")["key_id"] == "target"
    with pytest.raises(ValueError, match="unreported"):
        await t.step(2802)
    usage.accept(
        receipt,
        Report.model_validate(
            {
                "events": [
                    {
                        "event_id": "b" * 32,
                        "model": "model",
                        "expert": "alpha",
                        "started": 998,
                        "input_tokens": 32,
                        "output_tokens": 18,
                    }
                ],
                "final_count": 1,
            }
        ),
        now=2802,
    )
    assert await t.step(2802) == "validated"
    assert await t.step(3461) == "settling"
    with pytest.raises(ValueError, match="not_issuable"):
        t.repos.company_key_lifecycle_repo.begin_issuance("source", "source", "late", now=3461)
    assert await t.step(3462) == "available"
    assert await t.step(3463) == "idle"
    t.probe.assert_awaited_once()
    assert t.models.key("source")["account_id"] is None
    assert t.models.key("source")["next_usage_baseline"] is None
    t.repos.company_account_repo.provision(
        account_id="new",
        name="new",
        contact="",
        expires_at=999999,
        username="new",
        password_hash="fake",
        display_name="new",
        owner=True,
    )
    assert t.models.allocate("new") == "source"
    old, new = t.repos.company_key_lifecycle_repo.history("source")
    assert old["reported_tokens"] == 50 and old["final_usage"] is None and old["closed_at"] == 3462
    assert new["usage_baseline"] is None and new["closed_at"] is None
    with t.repo.db.connect() as c:
        audit_row = c.execute(
            "SELECT payload FROM audit_log WHERE action='company.model.key.auto_recycle'"
        ).fetchone()
        assert json.loads(audit_row["payload"])["binding"] == old["binding_id"]
        assert "fictional-encrypted" not in audit_row["payload"]


@pytest.mark.parametrize("outcome", ["pending", "unknown", "issued"])
async def test_unresolved_or_live_credentials_hold(transfer, outcome):
    t = transfer
    life = t.repos.company_key_lifecycle_repo
    life.begin_issuance("source", "source", "r", now=999)
    if outcome != "pending":
        life.finish_issuance("r", 2770 if outcome == "issued" else None, now=1000)
    t.move()
    with pytest.raises(ValueError, match="unsettled"):
        await t.step(2802)
    t.probe.assert_not_awaited()
    if outcome == "issued":
        with pytest.raises(ValueError, match="unreported"):
            await t.step(2830)


@pytest.mark.parametrize("change", ["return", "member", "disable", "archive", "history", "manual"])
async def test_state_changed_during_audit_prevents_release(transfer, change):
    t = transfer
    t.move()
    await t.step(2802)
    await t.step(3000)
    if change == "return":
        t.members.exit_team(
            t.ids["source"],
            change_id="return",
            expected_version=1,
            new_account_id="unused",
            now=3010,
        )
    else:
        with t.repo.db.transaction() as c:
            c.execute(
                {
                    "member": "UPDATE company_members SET account_id='source' WHERE kind!='owner'",
                    "disable": "UPDATE company_model_keys SET enabled=0 WHERE key_id='source'",
                    "archive": "UPDATE company_accounts SET enabled=1 WHERE account_id='source'",
                    "history": "DELETE FROM company_membership_history",
                    "manual": "UPDATE company_model_keys SET lifecycle='quarantined' WHERE key_id='source'",
                }[change]
            )
    assert await t.step(3500) == "idle"
    assert t.models.key("source")["account_id"] == "source"


async def test_stale_worker_cannot_claim_or_release(transfer):
    t = transfer
    t.move()
    stale = t.repo.candidate("source", 2802)
    await t.step(2802)
    with pytest.raises(ValueError, match="conflict"):
        t.repo.save(stale, {}, 2803)
    await t.step(3000)
    with t.repo.db.transaction() as c:
        c.execute("UPDATE company_model_catalogs SET payload_json=payload_json||' '")
    with pytest.raises(ValueError, match="changed_configuration"):
        await t.step(3500)


async def test_failed_probe_does_not_repeat_paid_calls(transfer):
    t = transfer
    t.move()
    t.probe.side_effect = RuntimeError("upstream")
    with pytest.raises(RuntimeError):
        await t.step(2802)
    with pytest.raises(ValueError, match="interrupted"):
        await t.step(3500)
    t.probe.assert_awaited_once()


async def test_actual_validation_calls_are_tagged_and_never_use_mother_for_chat(
    transfer, monkeypatch
):
    import time
    from dataclasses import replace

    import httpx
    from cryptography.fernet import Fernet

    from tests.support.company_model_probe import completion

    t = transfer
    t.move()
    key = Fernet.generate_key()
    job = t.repo.candidate("source", 2802)
    job = replace(
        job, key={**job.key, "encrypted_key": Fernet(key).encrypt(b"private-mock").decode()}
    )
    requests = []

    def handler(request):
        assert request.url.host == "ws-test.cn-beijing.maas.aliyuncs.com"
        if request.url.path.endswith("/tokens"):
            assert request.headers["authorization"] == "Bearer private-mock"
            return httpx.Response(
                200, json={"token": "st-dummy", "expires_at": int(time.time()) + 600}
            )
        assert request.headers["authorization"] == "Bearer st-dummy"
        assert request.headers["X-DashScope-Custom-Data"] == "kxcz-test"
        requests.append(request.url.path)
        return completion(request)

    client = httpx.AsyncClient
    monkeypatch.setattr(
        worker.httpx,
        "AsyncClient",
        lambda **kw: client(transport=httpx.MockTransport(handler), **kw),
    )
    await worker.validate(job, "kxcz-test", key)
    assert requests == ["/compatible-mode/v1/chat/completions"] * 3


@pytest.mark.parametrize(
    "old_approved, untracked_after, allowed",
    [(False, False, False), (True, False, True), (True, True, False)],
)
async def test_legacy_cutover_never_covers_new_missing_receipts(
    transfer, old_approved, untracked_after, allowed
):
    t = transfer
    life = t.repos.company_key_lifecycle_repo
    life.begin_issuance("source", "source", "historical", now=540)
    life.finish_issuance("historical", 650, now=541)
    binding = life.history("source")[0]["binding_id"]
    with t.repo.db.transaction() as c:
        c.execute("INSERT INTO company_usage_pre_upgrade(request_id) VALUES ('historical')")
    if untracked_after:
        life.begin_issuance("source", "source", "new-untracked", now=780)
        life.finish_issuance("new-untracked", 850, now=781)
    life.begin_issuance("source", "source", "new", now=860)
    life.finish_issuance("new", 950, now=861)
    usage = CompanyUsageRepo(t.repo.db)
    receipt = usage.issue(
        "new",
        t.repos.company_account_repo.member(t.ids["source"]),
        t.models.grant("source"),
        ["model"],
        now=861,
    )
    usage.accept(receipt, Report(events=[], final_count=0), now=980)
    t.move()
    repo = RecycleRepo(t.repo.db, approved_legacy_bindings=[binding] if old_approved else [])
    if allowed:
        assert await worker.tick(repo, "source", t.probe, clock=lambda: 2802) == "validated"
    else:
        with pytest.raises(ValueError, match="unreported"):
            await worker.tick(repo, "source", t.probe, clock=lambda: 2802)
        t.probe.assert_not_awaited()
