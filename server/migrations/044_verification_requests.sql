-- 044: authoritative persisted independent-verification requests renumbered from nested
-- Ergynth-main 043 to avoid collision with 043_independent_executions.
CREATE TABLE IF NOT EXISTS collaboration_verification_requests (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  cycle_id TEXT NOT NULL,
  binding_id TEXT NOT NULL,
  expected_independent_execution_id TEXT NOT NULL,
  expected_run_invocation_uri TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL,
  created_by TEXT NOT NULL,
  consumed_at TEXT NOT NULL DEFAULT '',
  UNIQUE (tenant_id, cycle_id, expected_independent_execution_id, binding_id)
);
CREATE INDEX IF NOT EXISTS idx_verification_requests_cycle ON collaboration_verification_requests(tenant_id, cycle_id, created_at);
