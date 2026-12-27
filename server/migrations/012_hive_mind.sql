-- 012: Ergynth independent Hive Mind (persistent identity, governance, memory,
-- agents, tasks with leases/fencing, collective reasoning, verification).
CREATE TABLE IF NOT EXISTS hive_identities (
  hive_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL UNIQUE REFERENCES tenants(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  fingerprint TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hive_keys (
  hive_id TEXT NOT NULL REFERENCES hive_identities(hive_id) ON DELETE CASCADE,
  key_id TEXT NOT NULL,
  secret TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (hive_id, key_id)
);
CREATE TABLE IF NOT EXISTS hive_governance (
  hive_id TEXT PRIMARY KEY REFERENCES hive_identities(hive_id) ON DELETE CASCADE,
  max_budget_tokens INTEGER NOT NULL DEFAULT 100000,
  max_budget_usd REAL NOT NULL DEFAULT 0,
  consensus_threshold REAL NOT NULL DEFAULT 0.6,
  min_verifiers INTEGER NOT NULL DEFAULT 1,
  lease_seconds REAL NOT NULL DEFAULT 60,
  require_approval_for_consequential INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hive_agents (
  hive_id TEXT NOT NULL REFERENCES hive_identities(hive_id) ON DELETE CASCADE,
  tenant_id TEXT NOT NULL,
  agent_id TEXT NOT NULL,
  specialist TEXT NOT NULL,
  capabilities TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'active',
  reputation REAL NOT NULL DEFAULT 0.5,
  model TEXT NOT NULL DEFAULT '',
  joined_at TEXT NOT NULL,
  PRIMARY KEY (hive_id, agent_id)
);
CREATE INDEX IF NOT EXISTS idx_hive_agents_caps ON hive_agents(hive_id, status);
CREATE TABLE IF NOT EXISTS hive_memory (
  id TEXT PRIMARY KEY,
  hive_id TEXT NOT NULL REFERENCES hive_identities(hive_id) ON DELETE CASCADE,
  tenant_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  key TEXT NOT NULL,
  content TEXT NOT NULL,
  digest TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0.5,
  source_agent TEXT,
  created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_hive_memory_dedupe ON hive_memory(hive_id, kind, key, digest);
CREATE TABLE IF NOT EXISTS hive_contributions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  hive_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  topic TEXT NOT NULL,
  agent_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  simulated INTEGER NOT NULL DEFAULT 1,
  answer TEXT NOT NULL,
  confidence REAL NOT NULL,
  evidence_digest TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hive_decisions (
  id TEXT PRIMARY KEY,
  hive_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  topic TEXT NOT NULL,
  status TEXT NOT NULL,
  consensus_answer TEXT,
  agreement REAL NOT NULL,
  threshold REAL NOT NULL,
  disagreement INTEGER NOT NULL DEFAULT 0,
  detail TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hive_tasks (
  id TEXT PRIMARY KEY,
  hive_id TEXT NOT NULL REFERENCES hive_identities(hive_id) ON DELETE CASCADE,
  tenant_id TEXT NOT NULL,
  goal_id TEXT,
  capability TEXT NOT NULL,
  payload TEXT NOT NULL,
  owner_agent_id TEXT,
  requester TEXT NOT NULL DEFAULT '',
  approval_id TEXT,
  approval_payload TEXT NOT NULL DEFAULT '{}',
  budget_reservation_id TEXT,
  status TEXT NOT NULL DEFAULT 'pending',
  lease_token TEXT,
  lease_expires TEXT,
  heartbeat_at TEXT,
  attempts INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 3,
  fence INTEGER NOT NULL DEFAULT 0,
  job_id TEXT,
  result TEXT,
  evidence_digest TEXT,
  verified_by TEXT,
  verified_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hive_tasks_hive ON hive_tasks(hive_id, status);
CREATE TABLE IF NOT EXISTS hive_task_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  hive_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  at TEXT NOT NULL,
  event TEXT NOT NULL,
  agent_id TEXT,
  detail TEXT
);
