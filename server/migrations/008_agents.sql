-- 008: agent manager (POL-WP-052c) and step assignments/history
CREATE TABLE IF NOT EXISTS agents (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  name TEXT NOT NULL, role TEXT NOT NULL, model TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'idle',
  capabilities TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL, UNIQUE(tenant_id, name)
);
CREATE TABLE IF NOT EXISTS agent_assignments (
  id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL, plan_id TEXT NOT NULL,
  revision INTEGER NOT NULL, step_key TEXT NOT NULL, capability TEXT NOT NULL,
  agent_id TEXT, status TEXT NOT NULL DEFAULT 'assigned', job_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assign_plan ON agent_assignments(plan_id, revision, step_key);
