import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from octop.infra.company_accounts import key_recycling as worker
from octop.infra.company_accounts.sls_usage import Anchor, AuditReader, LogSource
from octop.infra.db.repos.company_key_recycling import RecycleRepo
from tests.unit.test_company_membership import membership  # noqa: F401


def audit(i, *, tag="", at=800, tokens=7):
    return {
        "request_id": f"id-{i}",
        "apikey_id": "source",
        "workspace_id": "ws-test",
        "start_unix_timestamp": str(at * 1000),
        "duration": "55",
        "status_code": "200",
        "usage": json.dumps({"total_tokens": tokens}),
        "extras": json.dumps({"custom_data": tag}),
    }


@pytest.fixture
def audit_source():
    source = LogSource(
        project="test-project",
        logstore="audit",
        workspace="ws-test",
        retention_days=30,
        keys={"source": Anchor(since=100, tokens=1000, managed_only=True)},
    )
    rows = [audit(0)]
    client = Mock()
    resp = client.get_log.return_value
    resp.is_completed.return_value = True
    resp.get_count.side_effect = lambda: len(rows)
    resp.get_logs.side_effect = lambda: [
        Mock(
            get_contents=lambda x=x: x, get_time=lambda x=x: int(x["start_unix_timestamp"]) // 1000
        )
        for x in rows
    ]
    return AuditReader(source, client), rows


@pytest.fixture
def transfer(membership, audit_source):  # noqa: F811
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
    reader, rows = audit_source

    async def mock_probe(job, marker):
        rows.extend(audit(i, tag=marker, at=2803) for i in range(1, 4))

    probe = AsyncMock(side_effect=mock_probe)

    async def step(t):
        return await worker.tick(repo, reader, "source", probe, clock=lambda: t)

    def move():
        members.accept_invite("digest", ids["source"], now=1001)
        members.transfer("digest", ids["source"], now=1002, archive_confirmed=True)

    return SimpleNamespace(
        repo=repo,
        repos=repos,
        reader=reader,
        rows=rows,
        probe=probe,
        step=step,
        move=move,
        members=members,
        ids=ids,
        models=repos.company_model_repo,
    )


async def test_recycle_isolated_from_invitation_and_next_owner(transfer):
    t = transfer
    assert await t.step(2802) == "idle"
    t.move()
    assert await t.step(2801) == "idle"
    assert t.repos.company_account_repo.member(t.ids["source"])["account_id"] == "target"
    assert t.models.bound_key("target")["key_id"] == "target"
    assert await t.step(2802) == "validated"
    assert await t.step(3000) == "observed"
    assert await t.step(3461) == "settling"
    with pytest.raises(ValueError, match="not_issuable"):
        t.repos.company_key_lifecycle_repo.begin_issuance("source", "source", "late", now=3461)
    assert await t.step(3462) == "available"
    assert await t.step(3463) == "idle"
    t.probe.assert_awaited_once()
    assert t.models.key("source")["account_id"] is None
    assert t.models.key("source")["next_usage_baseline"] == 1028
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
    assert old["final_usage"] == 1007 and old["closed_at"] == 3462
    assert new["usage_baseline"] == 1028 and new["closed_at"] is None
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
        assert await t.step(2830) == "validated"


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


async def test_use_after_expiry_stays_held_before_probing(transfer):
    t = transfer
    t.move()
    t.rows.append(audit(42, at=1300))
    with pytest.raises(ValueError, match="unexpected_usage"):
        await t.step(2802)
    t.probe.assert_not_awaited()


async def test_failed_probe_does_not_repeat_paid_calls(transfer):
    t = transfer
    t.move()
    t.probe.side_effect = RuntimeError("upstream")
    with pytest.raises(RuntimeError):
        await t.step(2802)
    with pytest.raises(ValueError, match="interrupted"):
        await t.step(3500)
    t.probe.assert_awaited_once()


async def test_partial_sls_missing_marker_and_late_usage(transfer):
    t = transfer
    t.move()
    resp = t.reader.client.get_log.return_value
    resp.is_completed.return_value = False
    with pytest.raises(ValueError, match="partial"):
        await t.step(2802)
    t.probe.assert_not_awaited()
    resp.is_completed.return_value = True
    await t.step(2802)
    missing = t.rows.pop()
    assert await t.step(3000) == "indexing"
    with pytest.raises(ValueError, match="attribution"):
        await t.step(3500)
    t.rows.append(missing)
    assert await t.step(3501) == "observed"
    t.rows.append(audit(9, at=3150))
    with pytest.raises(ValueError, match="unexpected"):
        await t.step(3502)
    with pytest.raises(ValueError, match="stale"):
        await t.step(3800)


async def test_delayed_ingestion_requires_stable_reads_and_monotone_baseline(transfer):
    t = transfer
    t.move()
    with t.repo.db.transaction() as c:
        c.execute("UPDATE company_key_bindings SET usage_baseline=100000")
    await t.step(2802)
    await t.step(3000)
    t.rows.append(audit(10, at=900))
    assert await t.step(3200) == "observed"
    assert await t.step(3462) == "settling"
    with pytest.raises(ValueError, match="regression"):
        await t.step(3500)
    assert t.models.key("source")["account_id"] == "source"


def test_sls_deduplicates_and_checks_coverage(audit_source):
    reader, rows = audit_source
    rows.append(audit(0))
    assert reader.read("source", 5000).total == 1007
    rows.append(audit(0, tokens=9))
    with pytest.raises(ValueError, match="conflict"):
        reader.read("source", 5000)
    with pytest.raises(ValueError, match="coverage"):
        reader.read("source", 31 * 86400)
    reader.source.keys["source"].managed_only = False
    with pytest.raises(ValueError, match="unmanaged"):
        reader.read("source", 5000)


@pytest.mark.parametrize(
    "change",
    [
        {"workspace_id": "wrong"},
        {"apikey_id": "wrong"},
        {"usage": "{}"},
        {"usage.total_tokens": "-1"},
        {"duration": "NaN"},
        {"request_id": ""},
    ],
)
def test_missing_or_ambiguous_log_fields_block_reuse(audit_source, change):
    reader, rows = audit_source
    rows[0].update(change)
    with pytest.raises(ValueError):
        reader.read("source", 5000)


def test_unpageable_second_is_rejected(audit_source):
    reader, rows = audit_source
    rows[:] = [audit(i) for i in range(100)]
    with pytest.raises(ValueError, match="truncated"):
        reader.read("source", 5000)


def test_daily_rollover_requires_two_identical_sealed_days(transfer):
    t = transfer

    def day(at):
        return worker._ledger(t.repo, t.reader, "source", at, advance=True).source.keys["source"]

    after = 2 * 86400 + 110
    assert day(after).since == 100
    t.rows.append(audit(9))
    assert day(after + 301).since == 100
    assert day(after + 550).since == 100
    day(after + 602)
    assert day(after + 603) == Anchor(since=86500, tokens=1014, managed_only=True)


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


async def test_worker_sanitizes_provider_exceptions_and_skips_non_managed_keys(transfer, caplog):
    t = transfer
    t.move()
    t.reader.source.keys["source"].managed_only = False
    assert await worker.run(t.repo.db, t.reader) == 0
    t.reader.client.get_log.assert_not_called()
    t.reader.source.keys["source"].managed_only = True
    t.reader.client.get_log.side_effect = ValueError("review_secret-upstream-payload")
    assert await worker.run(t.repo.db, t.reader) == 1
    assert "held" in caplog.text and "secret-upstream" not in caplog.text


def test_apply_guard_does_not_create_a_missing_database(tmp_path, monkeypatch, audit_source):
    import sys

    reader, _ = audit_source
    config = tmp_path / "config.json"
    config.write_text(reader.source.model_dump_json())
    missing = tmp_path / "no.db"
    monkeypatch.setattr(
        sys, "argv", ["worker", "--config", str(config), "--apply", "--database", str(missing)]
    )
    monkeypatch.setenv("ALIBABA_CLOUD_ACCESS_KEY_ID", "fictional")
    monkeypatch.setenv("ALIBABA_CLOUD_ACCESS_KEY_SECRET", "fictional")
    monkeypatch.setenv("OCTOP_COMPANY_AUTH_MODE", "authority")
    monkeypatch.setattr(
        worker.importlib, "import_module", lambda name: SimpleNamespace(LogClient=Mock())
    )
    assert worker.main() == 1
    assert not missing.exists()
