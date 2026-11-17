-- v24 shipped. Remove the historical four-member ceiling without changing IDs,
-- memberships, credentials, or device sessions.
PRAGMA foreign_keys = OFF;
BEGIN IMMEDIATE;
CREATE TABLE company_members_upgrade (
 id INTEGER PRIMARY KEY AUTOINCREMENT, member_id TEXT NOT NULL UNIQUE,
 account_id TEXT NOT NULL REFERENCES company_accounts(account_id) ON DELETE CASCADE,
 user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
 kind TEXT NOT NULL CHECK(kind IN ('owner','member')), enabled INTEGER NOT NULL DEFAULT 1,
 seat INTEGER CHECK(seat >= 1), created_at BIGINT NOT NULL,
 UNIQUE(account_id,seat), CHECK((kind='owner' AND seat=1) OR (kind='member' AND (seat IS NULL OR seat>1)))
);
INSERT INTO company_members_upgrade SELECT * FROM company_members;
DROP TABLE company_members;
ALTER TABLE company_members_upgrade RENAME TO company_members;
CREATE INDEX idx_company_members_account ON company_members(account_id);
CREATE TABLE IF NOT EXISTS company_model_keys (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 key_id TEXT NOT NULL UNIQUE,
 workspace TEXT NOT NULL,
 region TEXT NOT NULL,
 description TEXT NOT NULL DEFAULT '',
 encrypted_key TEXT NOT NULL,
 enabled INTEGER NOT NULL DEFAULT 1,
 account_id TEXT UNIQUE REFERENCES company_accounts(account_id),
 created_at BIGINT NOT NULL,
 updated_at BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS company_model_grants (
 account_id TEXT PRIMARY KEY REFERENCES company_accounts(account_id) ON DELETE CASCADE,
 phase TEXT NOT NULL CHECK(phase IN ('trial','paid')),
 token_allowance BIGINT NOT NULL CHECK(token_allowance >= 0),
 starts_at BIGINT NOT NULL,
 expires_at BIGINT NOT NULL,
 first_purchase_at BIGINT,
 enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS company_model_catalogs (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 version TEXT NOT NULL UNIQUE,
 payload_json TEXT NOT NULL,
 validated_at BIGINT NOT NULL,
 created_at BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS company_model_publication (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),
 version TEXT NOT NULL REFERENCES company_model_catalogs(version),
 updated_at BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS company_phone_codes (
 challenge_id TEXT PRIMARY KEY, phone_hash TEXT NOT NULL, source_hash TEXT NOT NULL,
 code_hash TEXT NOT NULL, created_at BIGINT NOT NULL, expires_at BIGINT NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, verified INTEGER NOT NULL DEFAULT 0,
 consumed_at BIGINT
);
CREATE INDEX IF NOT EXISTS idx_company_phone_codes_phone ON company_phone_codes(phone_hash,created_at);
CREATE INDEX IF NOT EXISTS idx_company_phone_codes_source ON company_phone_codes(source_hash,created_at);
CREATE TABLE IF NOT EXISTS company_phone_trials (
 phone_hash TEXT PRIMARY KEY, account_id TEXT NOT NULL UNIQUE, claimed_at BIGINT NOT NULL
);
UPDATE _schema_version SET version=25;
COMMIT;
PRAGMA foreign_keys = ON;
