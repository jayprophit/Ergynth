-- 013: genuine Hive intelligence evidence, remote workers and execution leases.
CREATE TABLE IF NOT EXISTS hive_inferences (
  id TEXT PRIMARY KEY,
  hive_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  agent_id TEXT,
  task_id TEXT,
  provider TEXT NOT NULL,
  model TEXT NOT NULL DEFAULT '',
  simulated INTEGER NOT NULL DEFAULT 1,
  genuine_inference INTEGER NOT NULL DEFAULT 0,
  attempt INTEGER NOT NULL DEFAULT 1,
  request_digest TEXT NOT NULL,
  response_digest TEXT,
  usage_json TEXT,
  status TEXT NOT NULL DEFAULT 'ok',
  error TEXT,
  started_at TEXT NOT NULL,
  completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_hive_inf_hive ON hive_inferences(hive_id, started_at);
CREATE INDEX IF NOT EXISTS idx_hive_inf_genuine ON hive_inferences(hive_id, genuine_inference);

ALTER TABLE hive_tasks ADD COLUMN worker_id TEXT;

CREATE TABLE IF NOT EXISTS remote_workers (
  worker_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  token_hash TEXT NOT NULL UNIQUE,
  capabilities TEXT NOT NULL DEFAULT '[]',
  kinds TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  last_heartbeat TEXT,
  revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_remote_workers_tenant ON remote_workers(tenant_id, status);
