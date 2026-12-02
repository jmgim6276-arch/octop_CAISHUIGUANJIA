ALTER TABLE company_accounts ADD COLUMN trial_expires_at BIGINT;
ALTER TABLE company_accounts ADD COLUMN activated_at BIGINT;
UPDATE _schema_version SET version=24;
