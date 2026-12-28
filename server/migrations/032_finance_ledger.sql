-- 032: tenant-scoped double-entry finance ledger, allocation policies and simulated trading (Stage 109).
CREATE TABLE IF NOT EXISTS fin_accounts (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  owner_type TEXT NOT NULL CHECK(owner_type IN ('business','personal','customer','merchant')),
  owner_id TEXT NOT NULL,
  account_type TEXT NOT NULL CHECK(account_type IN ('asset','liability','equity','income','expense')),
  currency TEXT NOT NULL,
  purpose TEXT NOT NULL DEFAULT 'available',
  restricted INTEGER NOT NULL DEFAULT 0,
  mode TEXT NOT NULL DEFAULT 'simulation' CHECK(mode IN ('simulation','live')),
  created_at TEXT NOT NULL,
  UNIQUE(tenant_id, owner_type, owner_id, account_type, purpose, currency, restricted)
);
CREATE INDEX IF NOT EXISTS idx_fin_accounts_tenant ON fin_accounts(tenant_id, owner_type, owner_id);

CREATE TABLE IF NOT EXISTS fin_journal_entries (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  owner_type TEXT NOT NULL,
  owner_id TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'journal',
  idempotency_key TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  reversal_of TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE(tenant_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS fin_postings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  entry_id TEXT NOT NULL REFERENCES fin_journal_entries(id),
  tenant_id TEXT NOT NULL,
  account_id TEXT NOT NULL REFERENCES fin_accounts(id),
  direction TEXT NOT NULL CHECK(direction IN ('debit','credit')),
  amount_minor INTEGER NOT NULL CHECK(amount_minor > 0),
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fin_postings_account ON fin_postings(account_id);
CREATE INDEX IF NOT EXISTS idx_fin_postings_entry ON fin_postings(entry_id);

CREATE TABLE IF NOT EXISTS fin_allocation_policies (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  owner_type TEXT NOT NULL,
  owner_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  mode TEXT NOT NULL DEFAULT 'simulation' CHECK(mode IN ('simulation','live')),
  buckets_json TEXT NOT NULL,
  max_total_minor INTEGER,
  live_bps INTEGER NOT NULL DEFAULT 0,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(tenant_id, owner_type, owner_id, version)
);

CREATE TABLE IF NOT EXISTS fin_positions (
  tenant_id TEXT NOT NULL,
  owner_type TEXT NOT NULL,
  owner_id TEXT NOT NULL,
  symbol TEXT NOT NULL,
  quantity_micros INTEGER NOT NULL DEFAULT 0 CHECK(quantity_micros >= 0),
  cost_basis_minor INTEGER NOT NULL DEFAULT 0 CHECK(cost_basis_minor >= 0),
  PRIMARY KEY (tenant_id, owner_type, owner_id, symbol)
);

CREATE TABLE IF NOT EXISTS fin_sim_trades (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  owner_type TEXT NOT NULL,
  owner_id TEXT NOT NULL,
  symbol TEXT NOT NULL,
  side TEXT NOT NULL CHECK(side IN ('buy','sell')),
  quantity_micros INTEGER NOT NULL CHECK(quantity_micros > 0),
  price_micros INTEGER NOT NULL CHECK(price_micros > 0),
  exec_price_micros INTEGER NOT NULL,
  currency TEXT NOT NULL,
  fee_bps INTEGER NOT NULL DEFAULT 0,
  slippage_bps INTEGER NOT NULL DEFAULT 0,
  gross_minor INTEGER NOT NULL,
  fee_minor INTEGER NOT NULL,
  net_minor INTEGER NOT NULL,
  realised_pnl_minor INTEGER NOT NULL DEFAULT 0,
  entry_id TEXT NOT NULL DEFAULT '',
  idempotency_key TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(tenant_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS fin_reinvestments (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  trade_id TEXT NOT NULL,
  bucket TEXT NOT NULL,
  amount_minor INTEGER NOT NULL CHECK(amount_minor > 0),
  created_at TEXT NOT NULL,
  UNIQUE(tenant_id, trade_id, bucket)
);
