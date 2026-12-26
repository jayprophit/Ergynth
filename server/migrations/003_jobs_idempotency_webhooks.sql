-- 003: job idempotency keys, tenant budgets, webhook delivery state (POL-F051/056/062/064/065)

ALTER TABLE jobs ADD COLUMN idempotency_key TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_idem ON jobs(tenant_id, idempotency_key);

CREATE TABLE IF NOT EXISTS tenant_budgets (
  tenant_id       TEXT PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
  token_limit     INTEGER NOT NULL DEFAULT 100000,
  tokens_reserved INTEGER NOT NULL DEFAULT 0,
  tokens_used     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS webhook_deliveries (
  tenant_id    TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  event_id     TEXT NOT NULL,
  signature    TEXT NOT NULL,
  event_type   TEXT,
  payload      TEXT NOT NULL,
  status       TEXT NOT NULL DEFAULT 'received',   -- received | processed | failed
  received_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  processed_at TEXT,
  PRIMARY KEY (tenant_id, signature)
);
CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_status ON webhook_deliveries(status, received_at);
