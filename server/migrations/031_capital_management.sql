-- 031: simulated capital allocation, double-entry capital ledger and reinvestment.
CREATE TABLE IF NOT EXISTS capital_policies (
  tenant_id TEXT NOT NULL,
  scope TEXT NOT NULL CHECK(scope IN ('business','individual')),
  currency TEXT NOT NULL DEFAULT 'GBP',
  allocation_json TEXT NOT NULL DEFAULT '{}',
  reinvestment_json TEXT NOT NULL DEFAULT '{}',
  enabled INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (tenant_id, scope)
);
CREATE TABLE IF NOT EXISTS capital_accounts (
  tenant_id TEXT NOT NULL,
  scope TEXT NOT NULL,
  name TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('asset','liability','income','expense','equity')),
  currency TEXT NOT NULL DEFAULT 'GBP',
  balance_minor INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (tenant_id, scope, name)
);
CREATE TABLE IF NOT EXISTS capital_journals (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  scope TEXT NOT NULL,
  reference TEXT NOT NULL DEFAULT '',
  idempotency_key TEXT NOT NULL,
  memo TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE (tenant_id, scope, idempotency_key)
);
CREATE TABLE IF NOT EXISTS capital_entries (
  id TEXT PRIMARY KEY,
  journal_id TEXT NOT NULL,
  account TEXT NOT NULL,
  amount_minor INTEGER NOT NULL,
  FOREIGN KEY (journal_id) REFERENCES capital_journals(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_capital_entries_journal ON capital_entries(journal_id);
CREATE TABLE IF NOT EXISTS capital_trades (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  scope TEXT NOT NULL,
  asset TEXT NOT NULL,
  principal_minor INTEGER NOT NULL,
  gross_gain_minor INTEGER NOT NULL,
  fees_minor INTEGER NOT NULL,
  net_minor INTEGER NOT NULL,
  distributions_json TEXT NOT NULL DEFAULT '{}',
  idempotency_key TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (tenant_id, scope, idempotency_key)
);
CREATE TABLE IF NOT EXISTS capital_audit (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  scope TEXT NOT NULL,
  event TEXT NOT NULL,
  detail_json TEXT NOT NULL DEFAULT '{}',
  idempotency_key TEXT UNIQUE,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_capital_audit_scope ON capital_audit(tenant_id, scope, created_at);
