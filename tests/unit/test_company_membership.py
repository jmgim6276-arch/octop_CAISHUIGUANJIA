from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.company_membership import CompanyMembershipRepo
from octop.infra.db.services import RepoBundle


@pytest.fixture
def membership(tmp_path):
    db = SqlitePool(tmp_path / "members.db")
    run_migrations(db)
    repos = RepoBundle.from_pool(db)
    for aid in ("source", "target"):
        repos.company_account_repo.provision(
            account_id=aid,
            name=aid,
            contact="",
            expires_at=999999,
            username=aid,
            password_hash="fictional",
            display_name=aid,
            owner=True,
            trial=True,
            initial_grant=("trial", 1000000),
        )
        repos.company_model_repo.add_key(
            key_id=aid,
            workspace="ws-test",
            region="cn-beijing",
            description=aid,
            encrypted_key="fictional-encrypted",
        )
        repos.company_model_repo.allocate(aid)
    repos.company_model_repo.publish("v1", "{}", validated_at=1000)
    with db.transaction() as c:
        ids = {r["username"]: r["id"] for r in c.execute("SELECT id,username FROM users")}
        c.execute(
            "UPDATE company_user_origins SET verified_phone_hash='phone-source' WHERE user_id=?",
            (ids["source"],),
        )
    repo = CompanyMembershipRepo(db)
    repo.create_invite(
        invite_id="invite",
        token_hash="digest",
        account_id="target",
        actor_user_id=ids["target"],
        phone_hash="phone-source",
        now=1000,
    )
    yield repo, repos, ids
    db.close()


def test_preview_does_not_consume_invitation_and_accept_is_idempotent(membership):
    repo, _, ids = membership
    assert repo.invite("digest")["state"] == "invited"
    with pytest.raises(ValueError, match="phone_mismatch"):
        repo.accept_invite("digest", ids["target"], now=1001)
    assert repo.invite("digest")["state"] == "invited"
    first = repo.accept_invite("digest", ids["source"], now=1001)
    assert repo.accept_invite("digest", ids["source"], now=1002) == first
    assert first["state"] == "accepted"


def test_transfer_waits_for_online_tasks_but_offline_state_can_be_confirmed(membership):
    repo, repos, ids = membership
    member = repos.company_account_repo.member(ids["source"])
    sid = repos.company_account_repo.issue_session(
        member["member_id"], "device", "QA", "hash", "credential", 1
    )
    repo.accept_invite("digest", ids["source"], now=1001)
    repo.report_activity(sid, ids["source"], 0, 1, now=1002)
    for confirmed in (False, True):
        with pytest.raises(ValueError, match="waiting_for_tasks"):
            repo.transfer(
                "digest",
                ids["source"],
                now=1003,
                archive_confirmed=True,
                offline_confirmed=confirmed,
            )
    assert repos.company_account_repo.member(ids["source"])["account_id"] == "source"
    assert repo.invite("digest")["state"] == "accepted"
    with pytest.raises(ValueError, match="offline_confirmation_required"):
        repo.transfer("digest", ids["source"], now=1092, archive_confirmed=True)
    assert (
        repo.transfer(
            "digest", ids["source"], now=1093, archive_confirmed=True, offline_confirmed=True
        )["state"]
        == "completed"
    )
    with pytest.raises(ValueError, match="activity_session_stale"):
        repo.report_activity(sid, ids["source"], 0, 0, now=1094)


def test_finished_tasks_allow_switch_and_stale_versions_cannot_report_idle(membership):
    repo, repos, ids = membership
    member = repos.company_account_repo.member(ids["source"])
    sid = repos.company_account_repo.issue_session(
        member["member_id"], "device", "QA", "hash", "credential", 1
    )
    repo.accept_invite("digest", ids["source"], now=1001)
    with pytest.raises(ValueError, match="activity_session_stale"):
        repo.report_activity(sid, ids["source"], 99, 0, now=1002)
    with pytest.raises(ValueError, match="offline_confirmation_required"):
        repo.transfer("digest", ids["source"], now=1003, archive_confirmed=True)
    repo.report_activity(sid, ids["source"], 0, 0, now=1004)
    assert (
        repo.transfer("digest", ids["source"], now=1005, archive_confirmed=True)["state"]
        == "completed"
    )


def test_expired_or_revoked_invitation_cannot_be_accepted(membership):
    repo, _, ids = membership
    with pytest.raises(ValueError, match="unavailable"):
        repo.accept_invite("digest", ids["source"], now=87400)
    assert not repo.revoke_invite("invite", "source")
    assert repo.revoke_invite("invite", "target")
    with pytest.raises(ValueError, match="unavailable"):
        repo.accept_invite("digest", ids["source"], now=1001)


def test_concurrent_invitations_reserve_only_one_for_a_person(membership):
    repo, _, ids = membership
    repo.create_invite(
        invite_id="other",
        token_hash="other",
        account_id="target",
        actor_user_id=ids["target"],
        phone_hash="phone-source",
        now=1000,
    )

    def accept(token):
        try:
            return repo.accept_invite(token, ids["source"], now=1001)["state"]
        except ValueError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(accept, ("digest", "other")))
    assert sorted(outcomes) == ["accepted", "membership_change_pending"]


def test_transfer_archives_source_without_regrant_or_key_release(membership):
    repo, repos, ids = membership
    grants = {aid: repos.company_model_repo.grant(aid) for aid in ("source", "target")}
    repo.accept_invite("digest", ids["source"], now=1001)
    with pytest.raises(ValueError, match="confirmation_required"):
        repo.transfer("digest", ids["source"], now=1002, archive_confirmed=False)
    assert repos.company_account_repo.member(ids["source"])["account_id"] == "source"
    result = repo.transfer("digest", ids["source"], now=1003, archive_confirmed=True)
    assert repo.transfer("digest", ids["source"], now=1004, archive_confirmed=True) == result
    member = repos.company_account_repo.member(ids["source"])
    assert (member["account_id"], member["kind"]) == ("target", "member")
    old_account = repos.company_account_repo.account("source")
    assert old_account["enabled"] == 0
    assert old_account["expires_at"] == 999999
    old_key = repos.company_model_repo.bound_key("source")
    assert old_key["lifecycle"] == "pending_retirement"
    assert old_key["account_id"] == "source"
    assert {aid: repos.company_model_repo.grant(aid) for aid in grants} == grants
    with repo.db.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM company_membership_history").fetchone()[0] == 1
        assert (
            c.execute(
                "SELECT membership_version FROM company_user_origins WHERE user_id=?",
                (ids["source"],),
            ).fetchone()[0]
            == 1
        )


@pytest.mark.parametrize("origin", ["unknown", "company_created"])
def test_nonpersonal_origin_never_transfers(membership, origin):
    repo, repos, ids = membership
    repo.accept_invite("digest", ids["source"], now=1001)
    with repo.db.transaction() as c:
        c.execute(
            "UPDATE company_user_origins SET origin=? WHERE user_id=?", (origin, ids["source"])
        )
    with pytest.raises(ValueError, match="origin_not_personal"):
        repo.transfer("digest", ids["source"], now=1002, archive_confirmed=True)
    assert repos.company_account_repo.member(ids["source"])["account_id"] == "source"


def test_disabled_member_still_requires_owner_handoff(membership):
    repo, repos, ids = membership
    mid = repos.company_account_repo.provision(
        account_id="source",
        name="source",
        contact="",
        expires_at=999999,
        username="disabled",
        password_hash="fictional",
        display_name="disabled",
        owner=False,
    )
    with repo.db.transaction() as c:
        c.execute("UPDATE company_members SET enabled=0 WHERE member_id=?", (mid,))
    repo.accept_invite("digest", ids["source"], now=1001)
    with pytest.raises(ValueError, match="ownership_transfer_required"):
        repo.transfer("digest", ids["source"], now=1002, archive_confirmed=True)


@pytest.mark.parametrize("target_change", ["account", "grant", "key"])
def test_target_becomes_unavailable_while_waiting_keeps_source(membership, target_change):
    repo, repos, ids = membership
    repo.accept_invite("digest", ids["source"], now=1001)
    tables = {
        "account": "company_accounts",
        "grant": "company_model_grants",
        "key": "company_model_keys",
    }
    with repo.db.transaction() as c:
        c.execute(f"UPDATE {tables[target_change]} SET enabled=0 WHERE account_id='target'")
    with pytest.raises(ValueError, match="target_"):
        repo.transfer("digest", ids["source"], now=1002, archive_confirmed=True)
    assert repo.invite("digest")["state"] == "accepted"
    assert repos.company_account_repo.member(ids["source"])["account_id"] == "source"
    assert repos.company_model_repo.bound_key("source")["lifecycle"] == "bound"


def test_exit_restores_original_expiry_without_key_or_new_grant(membership):
    repo, repos, ids = membership
    repo.accept_invite("digest", ids["source"], now=1001)
    repo.transfer("digest", ids["source"], now=1002, archive_confirmed=True)
    with repo.db.transaction() as c:
        # The original key has been retired and detached by a later operator action.
        c.execute(
            "UPDATE company_model_keys SET account_id=NULL,lifecycle='retired' WHERE key_id='source'"
        )
    kwargs = {"change_id": "exit-1", "expected_version": 1, "new_account_id": "unused", "now": 1003}
    result = repo.exit_team(ids["source"], **kwargs)
    assert repo.exit_team(ids["source"], **kwargs) == result
    assert result["target_account_id"] == "source"
    assert repos.company_account_repo.account("source")["expires_at"] == 999999
    assert repos.company_account_repo.account("source")["enabled"] == 1
    assert repos.company_account_repo.member(ids["source"])["kind"] == "owner"
    assert repos.company_model_repo.bound_key("source") is None
    assert repos.company_model_repo.grant("source")["token_allowance"] == 1000000
    assert repos.company_model_repo.grant("source")["enabled"] == 0
    assert repos.company_model_repo.bound_key("target")["lifecycle"] == "bound"


def test_first_exit_does_not_create_trial_or_model_allowance(membership):
    repo, repos, ids = membership
    repo.accept_invite("digest", ids["source"], now=1001)
    repo.transfer("digest", ids["source"], now=1002, archive_confirmed=True)
    with repo.db.transaction() as c:
        c.execute(
            "UPDATE company_user_origins SET independent_account_id=NULL WHERE user_id=?",
            (ids["source"],),
        )
    repo.exit_team(
        ids["source"],
        change_id="first-exit",
        expected_version=1,
        new_account_id="new-independent",
        now=1003,
    )
    account = repos.company_account_repo.account("new-independent")
    assert account["expires_at"] == 0
    assert account["trial_expires_at"] is None
    assert repos.company_model_repo.grant("new-independent") is None
    assert repos.company_model_repo.bound_key("new-independent") is None


def test_exit_waits_for_tasks_and_records_offline_confirmation(membership):
    repo, repos, ids = membership
    repo.accept_invite("digest", ids["source"], now=1001)
    repo.transfer("digest", ids["source"], now=1002, archive_confirmed=True)
    member = repos.company_account_repo.member(ids["source"])
    sid = repos.company_account_repo.issue_session(
        member["member_id"], "device", "QA", "hash", "credential", 1
    )
    repo.report_activity(sid, ids["source"], 1, 2, now=1003)
    args = {
        "change_id": "exit-task",
        "expected_version": 1,
        "new_account_id": "unused",
        "now": 1004,
    }
    with pytest.raises(ValueError, match="waiting_for_tasks"):
        repo.exit_team(ids["source"], **args, offline_confirmed=True)
    assert repos.company_account_repo.member(ids["source"])["account_id"] == "target"
    args["now"] = 1093
    with pytest.raises(ValueError, match="offline_confirmation_required"):
        repo.exit_team(ids["source"], **args)
    result = repo.exit_team(ids["source"], **args, offline_confirmed=True)
    assert result["offline_confirmed"] == 1
    assert repos.company_account_repo.account("source")["expires_at"] == 999999


def test_stale_exit_confirmation_cannot_change_current_membership(membership):
    repo, repos, ids = membership
    repo.accept_invite("digest", ids["source"], now=1001)
    repo.transfer("digest", ids["source"], now=1002, archive_confirmed=True)
    with pytest.raises(ValueError, match="changed_since_acceptance"):
        repo.exit_team(
            ids["source"], change_id="stale", expected_version=0, new_account_id="unused", now=1003
        )
    assert repos.company_account_repo.member(ids["source"])["account_id"] == "target"


def add_successor(repos):
    repos.company_account_repo.provision(
        account_id="source",
        name="source",
        contact="",
        expires_at=999999,
        username="successor",
        password_hash="fictional",
        display_name="Successor",
        owner=False,
    )
    return next(
        m["user_id"]
        for m in repos.company_account_repo.members("source")
        if m["username"] == "successor"
    )


def test_ownership_requires_recipient_acceptance_and_preserves_entitlements(membership):
    repo, repos, ids = membership
    successor = add_successor(repos)
    grant = repos.company_model_repo.grant("source")
    repo.request_ownership("source", ids["source"], successor, transfer_id="handoff", now=1000)
    assert repos.company_account_repo.member(ids["source"])["kind"] == "owner"
    with pytest.raises(ValueError, match="unavailable"):
        repo.accept_ownership("handoff", ids["target"], now=1001)
    repo.accept_ownership("handoff", successor, now=1002)
    repo.accept_ownership("handoff", successor, now=1003)
    old = repos.company_account_repo.member(ids["source"])
    new = repos.company_account_repo.member(successor)
    assert old["kind"] == "member" and old["seat"] > 1
    assert new["kind"] == "owner" and new["seat"] == 1
    assert repos.company_model_repo.grant("source") == grant
    assert repos.company_model_repo.bound_key("source")["lifecycle"] == "bound"


def test_only_owner_can_appoint_admin_and_admin_cannot_promote_self(membership):
    repo, repos, ids = membership
    successor = add_successor(repos)
    repo.set_member_role("source", ids["source"], successor, "admin", now=1000)
    assert repos.company_account_repo.member(successor)["member_role"] == "admin"
    with pytest.raises(ValueError, match="owner_required"):
        repo.set_member_role("source", successor, ids["source"], "member", now=1001)
    with pytest.raises(ValueError, match="owner_required"):
        repo.set_member_role("source", successor, successor, "admin", now=1001)
    with pytest.raises(ValueError, match="owner_required"):
        repo.request_ownership("source", successor, ids["source"], transfer_id="attack", now=1001)


def test_handoff_rechecks_disabled_successor_and_expiry(membership):
    repo, repos, ids = membership
    successor = add_successor(repos)
    repo.request_ownership("source", ids["source"], successor, transfer_id="handoff", now=1000)
    with repo.db.transaction() as c:
        c.execute("UPDATE company_members SET enabled=0 WHERE user_id=?", (successor,))
    with pytest.raises(ValueError, match="successor_unavailable"):
        repo.accept_ownership("handoff", successor, now=1001)
    with repo.db.transaction() as c:
        c.execute("UPDATE company_members SET enabled=1 WHERE user_id=?", (successor,))
    with pytest.raises(ValueError, match="ownership_transfer_unavailable"):
        repo.accept_ownership("handoff", successor, now=87400)
    assert repos.company_account_repo.member(ids["source"])["kind"] == "owner"


def test_phone_binding_consumes_proof_without_reclassifying_unknown_origin(membership):
    repo, _, ids = membership
    with repo.db.transaction() as c:
        c.execute(
            "UPDATE company_user_origins SET origin='unknown' WHERE user_id=?", (ids["target"],)
        )
        c.execute(
            "INSERT INTO company_phone_codes(challenge_id,phone_hash,source_hash,code_hash,created_at,expires_at,verified) "
            "VALUES ('proof','phone-target','source','code',1000,1300,1)"
        )
    repo.bind_verified_phone(ids["target"], "proof", "phone-target", now=1001)
    with repo.db.connect() as c:
        row = c.execute(
            "SELECT * FROM company_user_origins WHERE user_id=?", (ids["target"],)
        ).fetchone()
        assert row["origin"] == "unknown"
        assert row["verified_phone_hash"] == "phone-target"
        assert (
            c.execute(
                "SELECT consumed_at FROM company_phone_codes WHERE challenge_id='proof'"
            ).fetchone()[0]
            == 1001
        )
    with pytest.raises(ValueError, match="phone_code_invalid"):
        repo.bind_verified_phone(ids["target"], "proof", "phone-target", now=1002)


def test_phone_already_owned_does_not_merge_accounts_or_consume_proof(membership):
    repo, _, ids = membership
    with repo.db.transaction() as c:
        c.execute(
            "INSERT INTO company_phone_codes(challenge_id,phone_hash,source_hash,code_hash,created_at,expires_at,verified) "
            "VALUES ('proof','phone-source','source','code',1000,1300,1)"
        )
    with pytest.raises(ValueError, match="phone_already_bound"):
        repo.bind_verified_phone(ids["target"], "proof", "phone-source", now=1001)
    with repo.db.connect() as c:
        assert (
            c.execute(
                "SELECT consumed_at FROM company_phone_codes WHERE challenge_id='proof'"
            ).fetchone()[0]
            is None
        )
        assert c.execute("SELECT COUNT(*) FROM company_members").fetchone()[0] == 2


def prepare_new_invitee(repo, ids):
    repo.create_invite(
        invite_id="new",
        token_hash="new-token-digest",
        account_id="target",
        actor_user_id=ids["target"],
        phone_hash="new-phone",
        now=1000,
    )
    with repo.db.transaction() as c:
        c.execute(
            "INSERT INTO company_phone_codes(challenge_id,phone_hash,source_hash,code_hash,created_at,expires_at,verified) "
            "VALUES ('new-proof','new-phone','source','code',1000,1300,1)"
        )


def test_invited_registration_joins_target_without_customer_key_or_trial(membership):
    repo, repos, ids = membership
    prepare_new_invitee(repo, ids)
    before = {aid: repos.company_model_repo.grant(aid) for aid in ("source", "target")}
    uid = repo.register_invited(
        token_hash="new-token-digest",
        username="new-person",
        password_hash="fictional-hash",
        challenge_id="new-proof",
        phone_hash="new-phone",
        now=1001,
    )
    member = repos.company_account_repo.member(uid)
    assert member["account_id"] == "target"
    assert member["kind"] == "member"
    assert member["member_role"] == "member"
    assert {aid: repos.company_model_repo.grant(aid) for aid in before} == before
    with repo.db.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM company_accounts").fetchone()[0] == 2
        assert c.execute("SELECT COUNT(*) FROM company_model_keys").fetchone()[0] == 2
        assert c.execute("SELECT COUNT(*) FROM company_phone_trials").fetchone()[0] == 0
        origin = c.execute("SELECT * FROM company_user_origins WHERE user_id=?", (uid,)).fetchone()
        assert origin["origin"] == "personal"
        assert origin["independent_account_id"] is None
    assert repo.invite("new-token-digest")["state"] == "completed"
    with pytest.raises(ValueError, match="invitation_unavailable"):
        repo.register_invited(
            token_hash="new-token-digest",
            username="duplicate",
            password_hash="fictional-hash",
            challenge_id="new-proof",
            phone_hash="new-phone",
            now=1002,
        )


def test_failed_invited_registration_rolls_back_proof_and_invitation(membership):
    import sqlite3

    repo, _, ids = membership
    prepare_new_invitee(repo, ids)
    with pytest.raises(sqlite3.IntegrityError):
        repo.register_invited(
            token_hash="new-token-digest",
            username="source",
            password_hash="fictional-hash",
            challenge_id="new-proof",
            phone_hash="new-phone",
            now=1001,
        )
    assert repo.invite("new-token-digest")["state"] == "invited"
    with repo.db.connect() as c:
        assert (
            c.execute(
                "SELECT consumed_at FROM company_phone_codes WHERE challenge_id='new-proof'"
            ).fetchone()[0]
            is None
        )
    assert repo.register_invited(
        token_hash="new-token-digest",
        username="corrected",
        password_hash="fictional-hash",
        challenge_id="new-proof",
        phone_hash="new-phone",
        now=1002,
    )


@pytest.mark.parametrize("invalid_state", [None, "grant", "history", "extra_member", "quarantined"])
def test_returned_personal_owner_can_retire_old_key_only_while_grant_awaits_review(
    membership, invalid_state
):
    import time

    from octop.infra.db.repos.company_key_lifecycle import CompanyKeyLifecycleRepo

    repo, repos, ids = membership
    repo.accept_invite("digest", ids["source"], now=1001)
    repo.transfer("digest", ids["source"], now=1002, archive_confirmed=True)
    repo.exit_team(
        ids["source"],
        change_id="return",
        expected_version=1,
        new_account_id="unused",
        now=1003,
    )
    lifecycle = CompanyKeyLifecycleRepo(repo.db)
    before = repos.company_model_repo.grant("source")
    with repo.db.transaction() as c:
        if invalid_state == "grant":
            c.execute("UPDATE company_model_grants SET enabled=1 WHERE account_id='source'")
        elif invalid_state == "history":
            c.execute(
                "UPDATE company_membership_history SET membership_version=99 WHERE change_id='return'"
            )
        elif invalid_state == "extra_member":
            c.execute(
                "UPDATE company_members SET account_id='source',seat=2,kind='member' WHERE user_id=?",
                (ids["target"],),
            )
        elif invalid_state == "quarantined":
            c.execute("UPDATE company_model_keys SET lifecycle='quarantined' WHERE key_id='source'")
    now = int(time.time()) + 1
    args = {
        "operator": "operator",
        "final_usage": 42,
        "cutoff_at": now,
        "upstream_stopped": True,
        "requests_reconciled": True,
        "note": "Final upstream usage checked",
        "now": now,
    }
    if invalid_state:
        with pytest.raises(ValueError, match="customer_still_has_members"):
            lifecycle.retire("source", **args)
        assert repos.company_model_repo.bound_key("source") is not None
    else:
        lifecycle.retire("source", **args)
        assert repos.company_model_repo.bound_key("source") is None
        assert repos.company_model_repo.key("source")["lifecycle"] == "retired"
        assert lifecycle.history("source")[0]["final_usage"] == 42
        assert repos.company_model_repo.grant("source") == before
        assert repos.company_account_repo.member(ids["source"])["account_id"] == "source"


def test_returned_allowance_requires_remaining_evidence_and_ready_key(membership, monkeypatch):
    repo, repos, ids = membership
    monkeypatch.setattr("octop.infra.db.repos.company_models.now_ts", lambda: 1004)
    repo.accept_invite("digest", ids["source"], now=1001)
    repo.transfer("digest", ids["source"], now=1002, archive_confirmed=True)
    repo.exit_team(
        ids["source"],
        change_id="review-exit",
        expected_version=1,
        new_account_id="unused",
        now=1003,
    )
    models = repos.company_model_repo
    assert models.restoration_work_items() == {"source": "retire_old_key"}
    evidence = "Upstream final usage verified; 42 tokens remain."
    with pytest.raises(ValueError, match="remaining_allowance_exceeds_original"):
        models.update_grant("source", enabled=False, token_allowance=1000001)
    with pytest.raises(ValueError, match="evidence_required"):
        models.update_grant("source", enabled=True, token_allowance=42)
    with pytest.raises(ValueError, match="replacement_key_required"):
        models.update_grant(
            "source", enabled=True, token_allowance=42, reconciliation_note=evidence
        )
    assert models.grant("source")["reconciliation_required"] == 1
    with repo.db.transaction() as c:
        c.execute(
            "UPDATE company_model_keys SET account_id=NULL,lifecycle='retired',enabled=0 WHERE key_id='source'"
        )
    assert models.restoration_work_items() == {"source": "allocate_key"}
    models.add_key(
        key_id="replacement",
        workspace="ws-test",
        region="cn-beijing",
        description="test",
        encrypted_key="fictional",
    )
    models.allocate("source")
    assert models.restoration_work_items() == {"source": "review_allowance"}
    monkeypatch.setattr("octop.infra.db.repos.company_models.now_ts", lambda: 1000000)
    with pytest.raises(ValueError, match="original_allowance_expired"):
        models.update_grant(
            "source", enabled=True, token_allowance=42, reconciliation_note=evidence
        )
    monkeypatch.setattr("octop.infra.db.repos.company_models.now_ts", lambda: 1004)
    models.update_grant("source", enabled=True, token_allowance=42, reconciliation_note=evidence)
    grant = models.grant("source")
    assert grant["reconciliation_required"] == 0
    assert grant["enabled"] == 1 and grant["token_allowance"] == 42
    assert grant["expires_at"] == 999999
    assert models.restoration_work_items() == {}


def test_allowance_review_migration_marks_preexisting_returned_accounts(membership):
    repo, repos, ids = membership
    repo.accept_invite("digest", ids["source"], now=1001)
    repo.transfer("digest", ids["source"], now=1002, archive_confirmed=True)
    repo.exit_team(
        ids["source"],
        change_id="legacy-return",
        expected_version=1,
        new_account_id="unused",
        now=1003,
    )
    with repo.db.transaction() as c:
        c.execute("ALTER TABLE company_model_grants DROP COLUMN reconciliation_required")
        c.execute("ALTER TABLE company_model_grants DROP COLUMN reconciliation_ceiling")
        c.execute("UPDATE _schema_version SET version=26")
    run_migrations(repo.db)
    run_migrations(repo.db)
    returned = repos.company_model_repo.grant("source")
    assert returned["reconciliation_required"] == 1
    assert returned["reconciliation_ceiling"] == returned["token_allowance"] == 1000000
    assert repos.company_model_repo.grant("target")["reconciliation_required"] == 0


def test_cloud_remark_confirmation_tracks_current_customer_snapshot(membership):
    _, repos, _ = membership
    models = repos.company_model_repo
    status = models.remark_status("source")
    assert status["suggested_remark"] == "source / source / source"
    assert not status["confirmed"]
    snapshot = {
        k: status[k] for k in ("account_id", "binding_id", "customer_name", "owner_username")
    }
    models.confirm_remark("source", snapshot=snapshot, operator="operator")
    assert models.remark_status("source")["confirmed_by"] == "operator"
    with models.db.transaction() as c:
        c.execute("UPDATE company_accounts SET name='New name' WHERE account_id='source'")
    assert not models.remark_status("source")["confirmed"]
    with pytest.raises(ValueError, match="key_remark_changed"):
        models.confirm_remark("source", snapshot=snapshot, operator="operator")
    with models.db.transaction() as c:
        c.execute(
            "UPDATE company_model_keys SET account_id=NULL,lifecycle='retired' WHERE key_id='source'"
        )
    with pytest.raises(ValueError, match="key_ownership_unresolved"):
        models.remark_status("source")
    with models.db.connect() as c:
        assert (
            c.execute(
                "SELECT COUNT(*) FROM audit_log WHERE action='company.model.remark.confirm'"
            ).fetchone()[0]
            == 1
        )


def test_pending_invitation_is_private_and_can_resume_without_token(membership):
    repo, repos, ids = membership
    assert repo.pending_invitation(ids["source"]) is None
    repo.accept_invite("digest", ids["source"], now=1001)
    pending = repo.pending_invitation(ids["source"])
    assert pending["invite_id"] == "invite"
    assert "token_hash" not in pending and "phone_hash" not in pending
    assert repo.pending_invitation(ids["target"]) is None
    with pytest.raises(ValueError, match="invitation_unavailable"):
        repo.transfer(None, ids["target"], invite_id="invite", archive_confirmed=True, now=1002)
    assert (
        repo.transfer(None, ids["source"], invite_id="invite", archive_confirmed=True, now=1002)[
            "state"
        ]
        == "completed"
    )
    assert repo.pending_invitation(ids["source"]) is None
    assert repos.company_account_repo.member(ids["source"])["account_id"] == "target"
    with pytest.raises(ValueError, match="invitation_unavailable"):
        repo.cancel_accepted_invitation(ids["source"], "invite", now=1003)


def test_recipient_can_cancel_reserved_invitation_without_membership_change(membership):
    repo, repos, ids = membership
    repo.accept_invite("digest", ids["source"], now=1001)
    with pytest.raises(ValueError, match="invitation_unavailable"):
        repo.cancel_accepted_invitation(ids["target"], "invite", now=1002)
    before = repos.company_model_repo.grant("source")
    repo.cancel_accepted_invitation(ids["source"], "invite", now=1003)
    repo.cancel_accepted_invitation(ids["source"], "invite", now=1004)
    assert repo.pending_invitation(ids["source"]) is None
    with pytest.raises(ValueError, match="invitation_unavailable"):
        repo.transfer(None, ids["source"], invite_id="invite", archive_confirmed=True, now=1005)
    assert repos.company_account_repo.member(ids["source"])["account_id"] == "source"
    assert repos.company_model_repo.grant("source") == before
    assert repos.company_model_repo.bound_key("source")["lifecycle"] == "bound"
