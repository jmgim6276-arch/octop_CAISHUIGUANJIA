CREATE TABLE IF NOT EXISTS company_accounts (
 id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT NOT NULL UNIQUE,
 name TEXT NOT NULL, contact TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1,
 expires_at BIGINT NOT NULL, created_at BIGINT NOT NULL, updated_at BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS company_members (
 id INTEGER PRIMARY KEY AUTOINCREMENT, member_id TEXT NOT NULL UNIQUE,
 account_id TEXT NOT NULL REFERENCES company_accounts(account_id) ON DELETE CASCADE,
 user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
 kind TEXT NOT NULL CHECK(kind IN ('owner','member')), enabled INTEGER NOT NULL DEFAULT 1,
 seat INTEGER CHECK(seat BETWEEN 1 AND 4), created_at BIGINT NOT NULL,
 UNIQUE(account_id,seat), CHECK((kind='owner' AND seat=1) OR (kind='member' AND (seat IS NULL OR seat>1)))
);
CREATE INDEX IF NOT EXISTS idx_company_members_account ON company_members(account_id);
CREATE TABLE IF NOT EXISTS company_sessions (
 id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL UNIQUE,
 token_hash TEXT NOT NULL UNIQUE, member_id TEXT NOT NULL REFERENCES company_members(member_id) ON DELETE CASCADE,
 device_id TEXT NOT NULL, device_name TEXT NOT NULL, credential_hash TEXT NOT NULL,
 created_at BIGINT NOT NULL, last_seen BIGINT NOT NULL, expires_at BIGINT NOT NULL,
 revoked_at BIGINT, UNIQUE(member_id,device_id)
);
UPDATE _schema_version SET version=23;
