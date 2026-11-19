from __future__ import annotations

from octop.infra.db import migrate
from octop.infra.db.pool import SqlitePool


def test_v25_upgrade_preserves_keys_and_only_classifies_proven_origins(tmp_path, monkeypatch):
    db = SqlitePool(tmp_path / "legacy.db")
    discover = migrate._discover
    try:
        with monkeypatch.context() as scoped:
            scoped.setattr(
                migrate,
                "_discover",
                lambda dialect: [(v, p) for v, p in discover(dialect) if v <= 25],
            )
            migrate.run_migrations(db)
        with db.transaction() as c:
            for uid, name in (
                (101, "verified"),
                (102, "unknown"),
                (103, "audited"),
                (104, "wrong-actor"),
                (105, "wrong-target"),
            ):
                c.execute(
                    "INSERT INTO company_accounts(account_id,name,expires_at,created_at,updated_at) "
                    "VALUES (?,?,99999,1,1)",
                    (name, name),
                )
                c.execute(
                    "INSERT INTO users(id,username,password_hash,role,created_at) "
                    "VALUES (?,?, 'hash','user',1)",
                    (uid, name),
                )
                c.execute(
                    "INSERT INTO company_members(member_id,account_id,user_id,kind,seat,created_at) "
                    "VALUES (?,?,?,'owner',1,1)",
                    (name, name, uid),
                )
            for actor, target in (
                ("audited", "audited"),
                ("operator", "wrong-actor"),
                ("wrong-target", "unknown"),
            ):
                c.execute(
                    "INSERT INTO audit_log(ts,actor,action,target) VALUES (2,?,'company.account.register',?)",
                    (actor, target),
                )
            c.execute(
                "INSERT INTO company_phone_trials(phone_hash,account_id,claimed_at) "
                "VALUES ('verified-phone-hash','verified',1)"
            )
            c.execute(
                "INSERT INTO company_model_keys(key_id,workspace,region,encrypted_key,account_id,created_at,updated_at) "
                "VALUES ('key','ws-test','cn-beijing','encrypted','verified',1,1)"
            )
        migrate.run_migrations(db)
        migrate.run_migrations(db)
        with db.connect() as c:
            origins = {
                r["user_id"]: dict(r) for r in c.execute("SELECT * FROM company_user_origins")
            }
            key = dict(c.execute("SELECT * FROM company_model_keys").fetchone())
            binding = dict(c.execute("SELECT * FROM company_key_bindings").fetchone())
        assert origins[101]["origin"] == "personal"
        assert origins[101]["independent_account_id"] == "verified"
        assert origins[101]["verified_phone_hash"] == "verified-phone-hash"
        assert origins[102]["origin"] == "unknown"
        assert origins[102]["verified_phone_hash"] is None
        assert origins[103]["origin"] == "personal"
        assert origins[103]["evidence"] == "legacy_registration_audit"
        assert origins[103]["independent_account_id"] == "audited"
        assert origins[103]["verified_phone_hash"] is None
        assert origins[104]["origin"] == origins[105]["origin"] == "unknown"
        assert key["account_id"] == "verified"
        assert key["lifecycle"] == "bound"
        assert key["encrypted_key"] == "encrypted"
        assert binding["imported"] == 1
        assert binding["bound_at"] is None
        assert binding["usage_baseline"] is None
        assert binding["account_id"] == "verified"
    finally:
        db.close()
