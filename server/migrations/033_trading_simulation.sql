-- 032: deterministic simulated multi-exchange trading strategies and runs.
CREATE TABLE IF NOT EXISTS trading_strategies (
  id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  scope TEXT NOT NULL CHECK(scope IN ('business','individual')),
  name TEXT NOT NULL,
  family TEXT NOT NULL,
  version TEXT NOT NULL DEFAULT '1',
  spec_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'simulation_only',
  created_at TEXT NOT NULL,
  PRIMARY KEY (tenant_id, scope, id)
);
CREATE TABLE IF NOT EXISTS trading_sim_runs (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  scope TEXT NOT NULL,
  strategy_id TEXT NOT NULL,
  asset TEXT NOT NULL,
  status TEXT NOT NULL,
  capital_minor INTEGER NOT NULL,
  fill_qty INTEGER NOT NULL DEFAULT 0,
  gross_minor INTEGER NOT NULL DEFAULT 0,
  fees_minor INTEGER NOT NULL DEFAULT 0,
  net_minor INTEGER NOT NULL DEFAULT 0,
  buy_venue TEXT NOT NULL DEFAULT '',
  sell_venue TEXT NOT NULL DEFAULT '',
  idempotency_key TEXT NOT NULL,
  detail_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  UNIQUE (tenant_id, scope, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_trading_sim_runs_scope ON trading_sim_runs(tenant_id, scope, created_at);
