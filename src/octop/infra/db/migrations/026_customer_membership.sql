BEGIN IMMEDIATE;
-- Partial legacy homes can lack audit history; create an empty canonical ledger.
CREATE TABLE IF NOT EXISTS audit_log (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  ts      INTEGER NOT NULL,
  actor   TEXT,
  action  TEXT NOT NULL,
  target  TEXT,
  payload TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);
CREATE INDEX IF NOT EXISTS idx_audit_actor ON audit_log(actor, ts);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_log(action, ts);
CREATE INDEX IF NOT EXISTS idx_audit_target ON audit_log(target, ts);
-- Preserve unknown provenance and usage baselines; never infer them as personal/zero.
ALTER TABLE company_model_keys ADD COLUMN lifecycle TEXT NOT NULL DEFAULT 'available'
 CHECK(lifecycle IN ('available','bound','pending_retirement','quarantined','retired'));
UPDATE company_model_keys SET lifecycle='bound' WHERE account_id IS NOT NULL;
CREATE TABLE company_user_origins (
 user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
 origin TEXT NOT NULL CHECK(origin IN ('personal','company_created','unknown')),
 evidence TEXT NOT NULL,
 independent_account_id TEXT REFERENCES company_accounts(account_id),
 verified_phone_hash TEXT UNIQUE,
 recorded_at BIGINT NOT NULL
);
INSERT INTO company_user_origins(user_id,origin,evidence,recorded_at)
 SELECT user_id,'unknown','legacy_requires_evidence',created_at FROM company_members;
UPDATE company_user_origins SET origin='personal',evidence='verified_phone_trial',
 independent_account_id=(SELECT m.account_id FROM company_members m WHERE m.user_id=company_user_origins.user_id),
 verified_phone_hash=(SELECT t.phone_hash FROM company_phone_trials t JOIN company_members m ON m.account_id=t.account_id WHERE m.user_id=company_user_origins.user_id AND m.kind='owner')
 WHERE user_id IN (SELECT m.user_id FROM company_members m JOIN company_phone_trials t ON t.account_id=m.account_id WHERE m.kind='owner');
-- A matching self-registration audit is evidence; generic account/member creation is not.
UPDATE company_user_origins SET origin='personal',
 evidence='legacy_registration_audit',
 independent_account_id=(SELECT m.account_id FROM company_members m WHERE m.user_id=company_user_origins.user_id)
 WHERE origin='unknown' AND user_id IN (
  SELECT m.user_id FROM company_members m JOIN users u ON u.id=m.user_id
  JOIN audit_log a ON a.target=m.account_id AND a.actor=u.username
  WHERE m.kind='owner' AND a.action='company.account.register' AND a.ts>=u.created_at
 );
CREATE TABLE company_membership_invites (
 invite_id TEXT PRIMARY KEY,
 token_hash TEXT NOT NULL UNIQUE,
 account_id TEXT NOT NULL REFERENCES company_accounts(account_id),
 actor_user_id INTEGER NOT NULL REFERENCES users(id),
 phone_hash TEXT NOT NULL,
 identity_origin TEXT NOT NULL DEFAULT 'personal' CHECK(identity_origin IN ('personal','company_created')),
 requested_username TEXT,
 state TEXT NOT NULL DEFAULT 'invited' CHECK(state IN ('invited','accepted','completed','revoked','expired')),
 accepted_user_id INTEGER REFERENCES users(id),
 accepted_source_id TEXT REFERENCES company_accounts(account_id),
 accepted_membership_version BIGINT,
 created_at BIGINT NOT NULL,
 expires_at BIGINT NOT NULL CHECK(expires_at>created_at AND expires_at<=created_at+86400),
 accepted_at BIGINT,
 completed_at BIGINT,
 CHECK((state IN ('accepted','completed') AND accepted_user_id IS NOT NULL AND accepted_at IS NOT NULL)
 OR state NOT IN ('accepted','completed'))
);
CREATE INDEX idx_company_membership_invites_account ON company_membership_invites(account_id,created_at);
CREATE UNIQUE INDEX idx_company_membership_invites_pending_user
 ON company_membership_invites(accepted_user_id) WHERE state='accepted';
ALTER TABLE company_accounts ADD COLUMN archived_at BIGINT;
ALTER TABLE company_user_origins ADD COLUMN membership_version BIGINT NOT NULL DEFAULT 0;
CREATE TABLE company_membership_history (
 change_id TEXT PRIMARY KEY,
 user_id INTEGER NOT NULL REFERENCES users(id),
 source_account_id TEXT NOT NULL REFERENCES company_accounts(account_id),
 target_account_id TEXT NOT NULL REFERENCES company_accounts(account_id),
 reason TEXT NOT NULL CHECK(reason IN ('invitation','exit')),
 origin_snapshot TEXT NOT NULL,
 offline_confirmed INTEGER NOT NULL DEFAULT 0 CHECK(offline_confirmed IN (0,1)),
 accepted_at BIGINT NOT NULL,
 executed_at BIGINT NOT NULL,
 membership_version BIGINT NOT NULL,
 UNIQUE(user_id,membership_version)
);
ALTER TABLE company_members ADD COLUMN member_role TEXT NOT NULL DEFAULT 'member'
 CHECK(member_role IN ('member','admin'));
CREATE TABLE company_ownership_transfers (
 transfer_id TEXT PRIMARY KEY,
 account_id TEXT NOT NULL REFERENCES company_accounts(account_id),
 source_user_id INTEGER NOT NULL REFERENCES users(id),
 target_user_id INTEGER NOT NULL REFERENCES users(id),
 state TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','completed','revoked','expired')),
 created_at BIGINT NOT NULL,
 expires_at BIGINT NOT NULL,
 completed_at BIGINT,
 CHECK(source_user_id<>target_user_id)
);
CREATE UNIQUE INDEX idx_company_ownership_pending_account
 ON company_ownership_transfers(account_id) WHERE state='pending';
ALTER TABLE company_model_keys ADD COLUMN next_usage_baseline BIGINT CHECK(next_usage_baseline>=0);
CREATE TABLE company_key_bindings (
 binding_id TEXT PRIMARY KEY,
 key_id TEXT NOT NULL REFERENCES company_model_keys(key_id),
 account_id TEXT NOT NULL REFERENCES company_accounts(account_id),
 customer_name TEXT NOT NULL,
 owner_username TEXT,
 bound_at BIGINT,
 imported INTEGER NOT NULL DEFAULT 0,
 usage_baseline BIGINT CHECK(usage_baseline>=0),
 final_usage BIGINT CHECK(final_usage>=0),
 closed_at BIGINT,
 closed_by TEXT,
 closure_note TEXT
);
CREATE UNIQUE INDEX idx_company_key_open_binding ON company_key_bindings(key_id) WHERE closed_at IS NULL;
INSERT INTO company_key_bindings(binding_id,key_id,account_id,customer_name,owner_username,imported)
 SELECT 'legacy:' || k.key_id,k.key_id,k.account_id,a.name,u.username,1
 FROM company_model_keys k JOIN company_accounts a ON a.account_id=k.account_id
 LEFT JOIN company_members m ON m.account_id=a.account_id AND m.kind='owner'
 LEFT JOIN users u ON u.id=m.user_id WHERE k.account_id IS NOT NULL;
CREATE TABLE company_key_credential_requests (
 request_id TEXT PRIMARY KEY,
 key_id TEXT NOT NULL REFERENCES company_model_keys(key_id),
 started_at BIGINT NOT NULL,
 completed_at BIGINT,
 expires_at BIGINT,
 outcome TEXT NOT NULL DEFAULT 'pending' CHECK(outcome IN ('pending','issued','unknown'))
);
CREATE INDEX idx_company_key_credential_requests_key ON company_key_credential_requests(key_id);
CREATE TABLE company_key_reuse_checks (
 check_id TEXT PRIMARY KEY,
 key_id TEXT NOT NULL REFERENCES company_model_keys(key_id),
 catalog_version TEXT NOT NULL,
 key_fingerprint TEXT NOT NULL,
 validated_at BIGINT NOT NULL,
 expires_at BIGINT NOT NULL,
 validated_by TEXT NOT NULL,
 consumed_at BIGINT,
 reused_by TEXT,
 usage_baseline BIGINT,
 measured_at BIGINT,
 note TEXT
);
ALTER TABLE company_sessions ADD COLUMN membership_protocol INTEGER NOT NULL DEFAULT 0 CHECK(membership_protocol>=0);
CREATE TABLE company_device_activity (
 session_id TEXT PRIMARY KEY,
 user_id INTEGER NOT NULL REFERENCES users(id),
 membership_version BIGINT NOT NULL,
 active_tasks INTEGER NOT NULL CHECK(active_tasks>=0),
 reported_at BIGINT NOT NULL
);
CREATE INDEX idx_company_device_activity_user ON company_device_activity(user_id);
CREATE TABLE company_password_notices (
 user_id INTEGER PRIMARY KEY REFERENCES users(id),
 requested_by INTEGER NOT NULL REFERENCES users(id),
 account_id TEXT NOT NULL REFERENCES company_accounts(account_id),
 requested_at BIGINT NOT NULL,
 completed_at BIGINT
);
CREATE TABLE company_activation_requests (
 account_id TEXT PRIMARY KEY REFERENCES company_accounts(account_id),
 requested_by INTEGER NOT NULL REFERENCES users(id),
 requested_at BIGINT NOT NULL,
 resolved_at BIGINT
);
UPDATE _schema_version SET version=26;
COMMIT;
