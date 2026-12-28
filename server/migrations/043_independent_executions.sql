-- 043: authoritative controller-registered independent verification executions.
CREATE TABLE IF NOT EXISTS collaboration_independent_executions (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  cycle_id TEXT NOT NULL,
  work_item_id TEXT NOT NULL,
  repository TEXT NOT NULL,
  candidate_commit TEXT NOT NULL,
  git_tree TEXT NOT NULL,
  original_execution_id TEXT NOT NULL,
  independent_execution_id TEXT NOT NULL,
  workflow_id TEXT NOT NULL,
  workflow_ref TEXT NOT NULL,
  workflow_sha TEXT NOT NULL,
  run_id TEXT NOT NULL,
  run_attempt TEXT NOT NULL,
  run_invocation_uri TEXT NOT NULL,
  policy_revision TEXT NOT NULL,
  evidence_digest TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('registered','running','verified','consumed','failed','revoked')),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (tenant_id, cycle_id, independent_execution_id)
);
CREATE INDEX IF NOT EXISTS idx_indep_exec_cycle ON collaboration_independent_executions(tenant_id, cycle_id, status);
