-- 036: persistent multi-AI collaboration protocols, cycles, messages, work items,
-- evidence, checkpoints and audit events. Tenant-scoped; no credentials stored.

CREATE TABLE IF NOT EXISTS collaboration_protocols (
  protocol_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  version TEXT NOT NULL,
  stages_json TEXT NOT NULL,
  digest TEXT NOT NULL,
  metadata_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  UNIQUE (name, version)
);

CREATE TABLE IF NOT EXISTS collaboration_cycles (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  protocol_id TEXT NOT NULL,
  programme_id TEXT NOT NULL DEFAULT '',
  business_id TEXT NOT NULL DEFAULT '',
  project_id TEXT NOT NULL DEFAULT '',
  repository_id TEXT NOT NULL DEFAULT '',
  objective TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('planned','running','review_requested','review_received','executing','completed','failed','paused','rejected','emergency_stopped')),
  current_stage TEXT NOT NULL DEFAULT 'discover',
  prompt_version TEXT NOT NULL DEFAULT '1.0',
  reviewer_id TEXT NOT NULL DEFAULT '',
  executor_id TEXT NOT NULL DEFAULT '',
  provider_id TEXT NOT NULL DEFAULT '',
  model_id TEXT NOT NULL DEFAULT '',
  iteration INTEGER NOT NULL DEFAULT 0,
  max_iterations INTEGER NOT NULL DEFAULT 3,
  budget_minor INTEGER NOT NULL DEFAULT 0,
  spent_minor INTEGER NOT NULL DEFAULT 0,
  idempotency_key TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_collab_cycles_tenant_status ON collaboration_cycles(tenant_id, status, updated_at);

CREATE TABLE IF NOT EXISTS collaboration_messages (
  id TEXT PRIMARY KEY,
  cycle_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  parent_message_id TEXT NOT NULL DEFAULT '',
  direction TEXT NOT NULL CHECK(direction IN ('outbound','inbound','internal')),
  sender_type TEXT NOT NULL CHECK(sender_type IN ('ai','human','system')),
  sender_id TEXT NOT NULL,
  recipient_type TEXT NOT NULL CHECK(recipient_type IN ('ai','human','system')),
  recipient_id TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  content_digest TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('queued','delivered','acknowledged','processed','failed','quarantined')),
  execution_status TEXT NOT NULL DEFAULT 'not_started',
  acceptance_status TEXT NOT NULL DEFAULT 'unverified',
  provider_id TEXT NOT NULL DEFAULT '',
  model_id TEXT NOT NULL DEFAULT '',
  prompt_version TEXT NOT NULL DEFAULT '1.0',
  evidence_refs_json TEXT NOT NULL DEFAULT '[]',
  usage_json TEXT NOT NULL DEFAULT '{}',
  expenditure_minor INTEGER NOT NULL DEFAULT 0,
  idempotency_key TEXT NOT NULL,
  created_at TEXT NOT NULL,
  delivered_at TEXT NOT NULL DEFAULT '',
  processed_at TEXT NOT NULL DEFAULT '',
  UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_collab_messages_cycle ON collaboration_messages(tenant_id, cycle_id, created_at);
CREATE INDEX IF NOT EXISTS idx_collab_messages_inbox ON collaboration_messages(tenant_id, recipient_id, status);

CREATE TABLE IF NOT EXISTS collaboration_work_items (
  id TEXT PRIMARY KEY,
  cycle_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  message_id TEXT NOT NULL DEFAULT '',
  capability TEXT NOT NULL,
  instruction TEXT NOT NULL,
  requirement_ids_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL CHECK(status IN ('queued','in_progress','blocked','completed','failed','cancelled')),
  assigned_agent_id TEXT NOT NULL DEFAULT '',
  evidence_digest TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_collab_work_cycle ON collaboration_work_items(tenant_id, cycle_id, status);

CREATE TABLE IF NOT EXISTS collaboration_evidence (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  cycle_id TEXT NOT NULL,
  message_id TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL,
  reference TEXT NOT NULL,
  digest TEXT NOT NULL,
  verified INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_collab_evidence_cycle ON collaboration_evidence(tenant_id, cycle_id, created_at);

CREATE TABLE IF NOT EXISTS collaboration_checkpoints (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  cycle_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  state_json TEXT NOT NULL,
  digest TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (tenant_id, cycle_id, seq)
);

CREATE TABLE IF NOT EXISTS collaboration_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL,
  cycle_id TEXT NOT NULL,
  message_id TEXT NOT NULL DEFAULT '',
  event TEXT NOT NULL,
  detail_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_collab_events_cycle ON collaboration_events(tenant_id, cycle_id, id);
