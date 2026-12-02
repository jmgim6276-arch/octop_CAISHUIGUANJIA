BEGIN IMMEDIATE;
ALTER TABLE company_model_grants ADD COLUMN reconciliation_required INTEGER NOT NULL DEFAULT 0;
ALTER TABLE company_model_grants ADD COLUMN reconciliation_ceiling BIGINT;
UPDATE company_model_grants SET reconciliation_required=1,reconciliation_ceiling=token_allowance
WHERE enabled=0 AND EXISTS (
 SELECT 1 FROM company_user_origins o JOIN company_members m ON m.user_id=o.user_id
 JOIN company_membership_history h ON h.user_id=o.user_id AND h.membership_version=o.membership_version
 WHERE o.independent_account_id=company_model_grants.account_id
 AND m.account_id=o.independent_account_id AND h.target_account_id=m.account_id AND h.reason='exit'
);
UPDATE _schema_version SET version=27;
COMMIT;
