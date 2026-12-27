-- 010: approval execution integrity (single-use consumption, durable intents,
-- delegation authority, audit events, notifications and escalation).
ALTER TABLE approvals ADD COLUMN payload_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE approvals ADD COLUMN consumed_at TEXT;
ALTER TABLE approvals ADD COLUMN consumed_by TEXT;
ALTER TABLE approvals ADD COLUMN execution_id TEXT;
ALTER TABLE approvals ADD COLUMN escalation_level INTEGER NOT NULL DEFAULT 0;
ALTER TABLE approvals ADD COLUMN escalated_at TEXT;

CREATE TABLE IF NOT EXISTS approval_delegations (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  delegator TEXT NOT NULL,
  delegate TEXT NOT NULL,
  action_prefix TEXT NOT NULL DEFAULT '',
  max_risk TEXT NOT NULL DEFAULT 'low',
  expires_at TEXT NOT NULL,
  revoked_at TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_approval_delegations_tenant ON approval_delegations(tenant_id, delegate, revoked_at);

CREATE TABLE IF NOT EXISTS approval_executions (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  approval_id TEXT NOT NULL,
  action TEXT NOT NULL,
  payload_digest TEXT NOT NULL,
  requester TEXT NOT NULL,
  executor TEXT NOT NULL,
  idempotency_key TEXT NOT NULL,
  provider_idempotency_key TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'running',
  attempts INTEGER NOT NULL DEFAULT 1,
  result_json TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  completed_at TEXT,
  UNIQUE(tenant_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_approval_executions_approval ON approval_executions(tenant_id, approval_id);

CREATE TABLE IF NOT EXISTS approval_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL,
  approval_id TEXT NOT NULL,
  at TEXT NOT NULL,
  event TEXT NOT NULL,
  actor TEXT,
  detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_approval_events_approval ON approval_events(tenant_id, approval_id, id);

CREATE TABLE IF NOT EXISTS notifications (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  subject_type TEXT NOT NULL,
  subject_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  recipient TEXT NOT NULL,
  message TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  read_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_notifications_tenant ON notifications(tenant_id, recipient, created_at);
