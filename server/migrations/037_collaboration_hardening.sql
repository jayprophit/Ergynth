-- 037: Stage 121 hardening for collaboration checkpoints, leases, budget
-- reservations and explicit acceptance status.
ALTER TABLE collaboration_checkpoints ADD COLUMN signature TEXT NOT NULL DEFAULT '';
ALTER TABLE collaboration_cycles ADD COLUMN acceptance_status TEXT NOT NULL DEFAULT 'unverified';

CREATE TABLE IF NOT EXISTS collaboration_leases (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  cycle_id TEXT NOT NULL,
  work_item_id TEXT NOT NULL,
  worker_id TEXT NOT NULL,
  lease_token TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('active','released','revoked','expired')),
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (tenant_id, lease_token)
);
CREATE INDEX IF NOT EXISTS idx_collab_leases_cycle ON collaboration_leases(tenant_id, cycle_id, status);

CREATE TABLE IF NOT EXISTS collaboration_budget_reservations (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  cycle_id TEXT NOT NULL,
  amount_minor INTEGER NOT NULL CHECK(amount_minor >= 0),
  status TEXT NOT NULL CHECK(status IN ('held','settled','released')),
  idempotency_key TEXT NOT NULL,
  message_id TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  settled_at TEXT NOT NULL DEFAULT '',
  UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_collab_budget_cycle ON collaboration_budget_reservations(tenant_id, cycle_id, status);
