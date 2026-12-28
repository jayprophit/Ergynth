-- 039: durable collaboration controller outbox, structured review outcomes and dead letters.
CREATE TABLE IF NOT EXISTS collaboration_outbox (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  cycle_id TEXT NOT NULL,
  event_type TEXT NOT NULL,
  payload_json TEXT NOT NULL DEFAULT '{}',
  idempotency_key TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('pending','dispatched','acknowledged','dead')),
  attempts INTEGER NOT NULL DEFAULT 0,
  available_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_collab_outbox_pending ON collaboration_outbox(tenant_id, status, available_at);

CREATE TABLE IF NOT EXISTS collaboration_review_outcomes (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  cycle_id TEXT NOT NULL,
  parent_message_id TEXT NOT NULL DEFAULT '',
  outcome TEXT NOT NULL,
  payload_json TEXT NOT NULL DEFAULT '{}',
  provider_id TEXT NOT NULL DEFAULT '',
  model_id TEXT NOT NULL DEFAULT '',
  reviewer_id TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_collab_review_outcomes ON collaboration_review_outcomes(tenant_id, cycle_id, created_at);
