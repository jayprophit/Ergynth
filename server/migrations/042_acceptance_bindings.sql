-- 042: persisted authoritative candidate/evidence bindings for production acceptance.
CREATE TABLE IF NOT EXISTS collaboration_candidate_bindings (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  cycle_id TEXT NOT NULL,
  work_item_id TEXT NOT NULL,
  repository TEXT NOT NULL,
  candidate_commit TEXT NOT NULL,
  git_tree TEXT NOT NULL,
  source_manifest_digest TEXT NOT NULL,
  test_suite_digest TEXT NOT NULL,
  acceptance_criteria_digest TEXT NOT NULL,
  original_execution_id TEXT NOT NULL,
  evidence_manifest_digest TEXT NOT NULL,
  verification_policy_revision TEXT NOT NULL,
  producer_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (tenant_id, cycle_id, work_item_id, evidence_manifest_digest)
);
CREATE INDEX IF NOT EXISTS idx_candidate_bindings_cycle ON collaboration_candidate_bindings(tenant_id, cycle_id, created_at);
