BEGIN;
-- Separate reported software usage from operator-confirmed upstream counters.
-- Freeze only pre-migration requests. Never infer coverage from a device clock.
CREATE TABLE IF NOT EXISTS company_usage_pre_upgrade (
 request_id TEXT PRIMARY KEY REFERENCES company_key_credential_requests(request_id)
);
INSERT INTO company_usage_pre_upgrade(request_id)
 SELECT request_id FROM company_key_credential_requests WHERE outcome='issued'
 AND expires_at<CAST(EXTRACT(EPOCH FROM CURRENT_TIMESTAMP) AS BIGINT)-60
 ON CONFLICT(request_id) DO NOTHING;
CREATE TABLE IF NOT EXISTS company_usage_tickets (
 request_id TEXT PRIMARY KEY REFERENCES company_key_credential_requests(request_id),
 proof_hash TEXT UNIQUE NOT NULL,
 binding_id TEXT NOT NULL REFERENCES company_key_bindings(binding_id),
 member_id TEXT NOT NULL,
 username TEXT NOT NULL,
 phase TEXT NOT NULL,
 grant_start BIGINT NOT NULL,
 issued_at BIGINT NOT NULL,
 expires_at BIGINT NOT NULL,
 models_json TEXT NOT NULL,
 synced_at BIGINT,
 sealed_at BIGINT
);
CREATE INDEX IF NOT EXISTS idx_company_usage_binding ON company_usage_tickets(binding_id,phase,grant_start);
CREATE TABLE IF NOT EXISTS company_usage_events (
 request_id TEXT NOT NULL REFERENCES company_usage_tickets(request_id),
 event_id TEXT NOT NULL,
 model TEXT NOT NULL,
 expert TEXT NOT NULL,
 started BIGINT NOT NULL,
 input_tokens BIGINT NOT NULL,
 output_tokens BIGINT NOT NULL,
 PRIMARY KEY(request_id,event_id)
);
-- Local durable queue, scoped solely to an authority URL. No model API keys.
CREATE TABLE IF NOT EXISTS company_usage_queue (
 ticket_id TEXT PRIMARY KEY,
 authority TEXT NOT NULL,
 receipt TEXT NOT NULL,
 expires_at BIGINT NOT NULL,
 acknowledged INTEGER NOT NULL DEFAULT 0,
 retry_after BIGINT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS company_usage_outbox (
 event_id TEXT PRIMARY KEY,
 ticket_id TEXT NOT NULL REFERENCES company_usage_queue(ticket_id) ON DELETE CASCADE,
 model TEXT NOT NULL,
 expert TEXT NOT NULL,
 started BIGINT NOT NULL,
 input_tokens BIGINT,
 output_tokens BIGINT
);
CREATE INDEX IF NOT EXISTS idx_company_usage_outbox_ticket ON company_usage_outbox(ticket_id);
UPDATE _schema_version SET version=28;
COMMIT;
