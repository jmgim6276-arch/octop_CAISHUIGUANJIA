BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS customers (
 id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id TEXT NOT NULL UNIQUE,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 payload TEXT NOT NULL, deleted_at INTEGER, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_customers_owner ON customers(user_id, deleted_at);
CREATE TABLE IF NOT EXISTS customer_archive_items (
 id INTEGER PRIMARY KEY AUTOINCREMENT, archive_item_id TEXT NOT NULL UNIQUE,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 source_key TEXT NOT NULL, payload TEXT NOT NULL, deleted_at INTEGER,
 created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, UNIQUE(user_id,source_key)
);
CREATE INDEX IF NOT EXISTS idx_customer_items_owner ON customer_archive_items(user_id, deleted_at);
CREATE TABLE IF NOT EXISTS customer_archive_links (
 id INTEGER PRIMARY KEY AUTOINCREMENT, archive_link_id TEXT NOT NULL UNIQUE,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 customer_id TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
 archive_item_id TEXT NOT NULL REFERENCES customer_archive_items(archive_item_id) ON DELETE CASCADE,
 payload TEXT NOT NULL, deleted_at INTEGER, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
 UNIQUE(customer_id,archive_item_id)
);
CREATE TABLE IF NOT EXISTS customer_followups (
 id INTEGER PRIMARY KEY AUTOINCREMENT, followup_id TEXT NOT NULL UNIQUE,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 customer_id TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
 payload TEXT NOT NULL, deleted_at INTEGER, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS customer_archive_jobs (
 id INTEGER PRIMARY KEY AUTOINCREMENT, archive_job_id TEXT NOT NULL UNIQUE,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 job_key TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', run_after INTEGER NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, payload TEXT NOT NULL, deleted_at INTEGER,
 created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, UNIQUE(user_id,job_key)
);
CREATE INDEX IF NOT EXISTS idx_customer_jobs_due ON customer_archive_jobs(state,run_after);

CREATE TABLE usage_log_customer_upgrade (
 id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL,
 agent_id TEXT REFERENCES agents(agent_id) ON DELETE SET NULL,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 thread_id TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',
 input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0,
 total_tokens INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT 'chat',
 uncached_input_tokens INTEGER NOT NULL DEFAULT 0, cache_read_tokens INTEGER NOT NULL DEFAULT 0,
 cache_write_tokens INTEGER NOT NULL DEFAULT 0, reasoning_tokens INTEGER NOT NULL DEFAULT 0,
 model_calls INTEGER NOT NULL DEFAULT 1
);
INSERT INTO usage_log_customer_upgrade(id,ts,agent_id,user_id,thread_id,model,input_tokens,output_tokens,total_tokens,source,uncached_input_tokens,cache_read_tokens,cache_write_tokens,reasoning_tokens,model_calls)
SELECT id,ts,agent_id,user_id,thread_id,model,input_tokens,output_tokens,total_tokens,source,uncached_input_tokens,cache_read_tokens,cache_write_tokens,reasoning_tokens,model_calls FROM usage_log;
DROP TABLE IF EXISTS usage_log;
ALTER TABLE usage_log_customer_upgrade RENAME TO usage_log;
CREATE INDEX idx_usage_log_ts ON usage_log(ts);
CREATE INDEX idx_usage_log_user ON usage_log(user_id,ts);
CREATE INDEX idx_usage_log_agent ON usage_log(agent_id,ts);
CREATE INDEX idx_usage_log_thread ON usage_log(thread_id,ts);
UPDATE _schema_version SET version = 22;
COMMIT;
