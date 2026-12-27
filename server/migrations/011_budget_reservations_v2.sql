-- 011: F087/F115 budget reservation ownership, expiry, streaming usage,
-- provider reconciliation, refunds and durable audit evidence.
ALTER TABLE budget_reservations ADD COLUMN owner TEXT;
ALTER TABLE budget_reservations ADD COLUMN task_id TEXT;
ALTER TABLE budget_reservations ADD COLUMN worker_id TEXT;
ALTER TABLE budget_reservations ADD COLUMN expires_at TEXT;
ALTER TABLE budget_reservations ADD COLUMN status TEXT NOT NULL DEFAULT 'open';
ALTER TABLE budget_reservations ADD COLUMN provider TEXT;
ALTER TABLE budget_reservations ADD COLUMN provider_request_id TEXT;
ALTER TABLE budget_reservations ADD COLUMN refunded_tokens INTEGER NOT NULL DEFAULT 0;
ALTER TABLE budget_reservations ADD COLUMN refunded_usd REAL NOT NULL DEFAULT 0;
ALTER TABLE budget_reservations ADD COLUMN updated_at TEXT;

CREATE TABLE IF NOT EXISTS system_limits (
  name TEXT PRIMARY KEY,
  usd_limit REAL NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS provider_usage (
  id TEXT PRIMARY KEY,
  tenant_id TEXT,
  reservation_id TEXT,
  provider TEXT NOT NULL,
  provider_request_id TEXT NOT NULL,
  tokens INTEGER NOT NULL DEFAULT 0,
  usd REAL NOT NULL DEFAULT 0,
  recorded_at TEXT NOT NULL,
  UNIQUE(provider, provider_request_id)
);

CREATE TABLE IF NOT EXISTS budget_usage_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  reservation_id TEXT NOT NULL,
  event_key TEXT,
  at TEXT NOT NULL,
  tokens INTEGER NOT NULL DEFAULT 0,
  usd REAL NOT NULL DEFAULT 0,
  source TEXT NOT NULL DEFAULT 'stream',
  UNIQUE(reservation_id, event_key)
);

CREATE TABLE IF NOT EXISTS budget_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  reservation_id TEXT NOT NULL,
  tenant_id TEXT,
  at TEXT NOT NULL,
  event TEXT NOT NULL,
  detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_budget_events_res ON budget_events(reservation_id, id);
