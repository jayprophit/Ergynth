-- 034: finance consolidation state (Stage 109A).
-- Records adoption of the legacy capital_* subsystem (031) into the canonical
-- double-entry fin_* ledger (032). Legacy tables remain as preserved historical records.
CREATE TABLE IF NOT EXISTS finance_consolidation_state (
  tenant_id TEXT PRIMARY KEY,
  status TEXT NOT NULL CHECK(status IN ('adopted')),
  legacy_journals INTEGER NOT NULL DEFAULT 0,
  translated_journals INTEGER NOT NULL DEFAULT 0,
  legacy_trades INTEGER NOT NULL DEFAULT 0,
  legacy_policies INTEGER NOT NULL DEFAULT 0,
  account_map_json TEXT NOT NULL DEFAULT '{}',
  ledger_digest TEXT NOT NULL,
  adopted_at TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT ''
);
