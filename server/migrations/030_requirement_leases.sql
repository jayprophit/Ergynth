-- 030: atomic requirement assignment leases with expiry/recovery.
CREATE TABLE IF NOT EXISTS requirement_work_leases (
  tenant_id TEXT NOT NULL,
  requirement_id TEXT NOT NULL,
  lease_id TEXT NOT NULL,
  worker_id TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  acquired_at TEXT NOT NULL,
  heartbeat_at TEXT NOT NULL,
  expires_at REAL NOT NULL,
  PRIMARY KEY (tenant_id, requirement_id)
);
CREATE INDEX IF NOT EXISTS idx_requirement_work_leases_expiry ON requirement_work_leases(tenant_id, status, expires_at);
