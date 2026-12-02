ALTER TABLE company_accounts ADD COLUMN IF NOT EXISTS trial_expires_at BIGINT;
ALTER TABLE company_accounts ADD COLUMN IF NOT EXISTS activated_at BIGINT;
UPDATE _schema_version SET version=24;
