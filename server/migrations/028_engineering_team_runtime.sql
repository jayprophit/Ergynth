-- 028: engineering team agent leases, inter-agent messages and team/private memory.
CREATE TABLE IF NOT EXISTS team_agent_leases (
  task_id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  agent_role TEXT NOT NULL,
  worker_id TEXT NOT NULL,
  lease_id TEXT NOT NULL,
  acquired_at TEXT NOT NULL,
  heartbeat_at TEXT NOT NULL,
  expires_at REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'active'
);
CREATE INDEX IF NOT EXISTS idx_team_agent_leases_run ON team_agent_leases(run_id, status);
CREATE TABLE IF NOT EXISTS team_agent_messages (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  from_role TEXT NOT NULL,
  to_role TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'result',
  content TEXT NOT NULL DEFAULT '',
  digest TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_team_agent_messages_run ON team_agent_messages(run_id, created_at);
CREATE TABLE IF NOT EXISTS team_agent_memory (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  agent_role TEXT NOT NULL,
  scope TEXT NOT NULL CHECK(scope IN ('private','team')),
  mem_key TEXT NOT NULL,
  value_json TEXT NOT NULL,
  digest TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_team_agent_memory_run ON team_agent_memory(run_id, scope, agent_role);
