-- 007: immutable plan revision history (POL-F125)
CREATE TABLE IF NOT EXISTS plan_revisions (
  id TEXT PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
  tenant_id TEXT NOT NULL, revision INTEGER NOT NULL, plan_json TEXT NOT NULL,
  created_at TEXT NOT NULL, UNIQUE(plan_id, revision)
);
CREATE TABLE IF NOT EXISTS plan_step_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id TEXT NOT NULL, tenant_id TEXT NOT NULL,
  revision INTEGER NOT NULL, step_key TEXT NOT NULL, event TEXT NOT NULL,
  job_id TEXT, evidence_digest TEXT, detail TEXT, created_at TEXT NOT NULL
);
