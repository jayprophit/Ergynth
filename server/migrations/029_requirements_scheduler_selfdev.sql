-- 029: persistent autonomous requirements scheduler and controlled self-development runs.
CREATE TABLE IF NOT EXISTS requirement_work_state (
  tenant_id TEXT NOT NULL,
  requirement_id TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  deferrals INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'queued',
  assigned_role TEXT NOT NULL DEFAULT '',
  last_note TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL,
  PRIMARY KEY (tenant_id, requirement_id)
);
CREATE TABLE IF NOT EXISTS self_dev_runs (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  objective TEXT NOT NULL,
  requirement_id TEXT NOT NULL DEFAULT '',
  repository TEXT NOT NULL,
  base_commit TEXT NOT NULL,
  workspace_digest TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'prepared',
  changeset_json TEXT NOT NULL DEFAULT '{}',
  verification_json TEXT NOT NULL DEFAULT '{}',
  branch_name TEXT NOT NULL DEFAULT '',
  pr_number INTEGER,
  merge_commit TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
