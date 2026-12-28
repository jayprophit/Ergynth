-- 038: Stage 124A durable worker registry, lease fencing tokens and heartbeats.
ALTER TABLE collaboration_leases ADD COLUMN fencing_token INTEGER NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS collaboration_workers (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  worker_id TEXT NOT NULL,
  token_hash TEXT NOT NULL,
  capabilities_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL CHECK(status IN ('active','suspended','revoked')),
  last_heartbeat_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (tenant_id, worker_id)
);
CREATE INDEX IF NOT EXISTS idx_collab_workers_tenant ON collaboration_workers(tenant_id, status);
