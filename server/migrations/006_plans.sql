-- 006: standalone autonomous planner persistence (POL-WP-052a/052b)
CREATE TABLE IF NOT EXISTS plans (
  id          TEXT PRIMARY KEY,
  tenant_id   TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  company_id  TEXT,
  objective   TEXT NOT NULL,
  revision    INTEGER NOT NULL DEFAULT 1,
  status      TEXT NOT NULL DEFAULT 'approved',
  plan_json   TEXT NOT NULL,
  fingerprint TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_plans_fingerprint ON plans(tenant_id, fingerprint);
CREATE TABLE IF NOT EXISTS plan_steps (
  plan_id     TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
  tenant_id   TEXT NOT NULL,
  step_key    TEXT NOT NULL,
  position    INTEGER NOT NULL,
  title       TEXT NOT NULL,
  capability  TEXT NOT NULL,
  depends_on  TEXT NOT NULL DEFAULT '[]',
  acceptance  TEXT NOT NULL DEFAULT '[]',
  agent       TEXT NOT NULL DEFAULT '',
  est_tokens  INTEGER NOT NULL DEFAULT 0,
  status      TEXT NOT NULL DEFAULT 'pending',
  job_id      TEXT,
  updated_at  TEXT NOT NULL,
  PRIMARY KEY (plan_id, step_key)
);
