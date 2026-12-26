-- 005: reservation ids, monetary ledger (POL-F081/082), finance invariants (POL-F091/092/094/095)

CREATE TABLE IF NOT EXISTS budget_reservations (
  id          TEXT PRIMARY KEY,
  tenant_id   TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  tokens      INTEGER NOT NULL DEFAULT 0,
  usd         REAL NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  settled_at  TEXT,
  tokens_used INTEGER,
  usd_used    REAL
);
CREATE INDEX IF NOT EXISTS idx_budget_res_open ON budget_reservations(tenant_id, settled_at);

ALTER TABLE tenant_budgets ADD COLUMN usd_limit REAL NOT NULL DEFAULT 0;
ALTER TABLE tenant_budgets ADD COLUMN usd_reserved REAL NOT NULL DEFAULT 0;
ALTER TABLE tenant_budgets ADD COLUMN usd_used REAL NOT NULL DEFAULT 0;

ALTER TABLE journal_entries ADD COLUMN idempotency_key TEXT;
ALTER TABLE journal_entries ADD COLUMN currency TEXT NOT NULL DEFAULT 'USD';
ALTER TABLE journal_entries ADD COLUMN company_id TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_journal_idem ON journal_entries(tenant_id, idempotency_key);

ALTER TABLE accounts ADD COLUMN currency TEXT NOT NULL DEFAULT 'USD';
ALTER TABLE accounts ADD COLUMN company_id TEXT;

-- cross-tenant invariant enforced by the database (POL-F092/F093)
CREATE TRIGGER IF NOT EXISTS trg_journal_line_same_tenant
BEFORE INSERT ON journal_lines
BEGIN
  SELECT RAISE(ABORT, 'journal line account must belong to the same tenant as its entry')
  WHERE (SELECT a.tenant_id FROM accounts a WHERE a.id = NEW.account_id)
     IS NOT (SELECT e.tenant_id FROM journal_entries e WHERE e.id = NEW.entry_id);
END;

CREATE TRIGGER IF NOT EXISTS trg_journal_line_one_side
BEFORE INSERT ON journal_lines
BEGIN
  SELECT RAISE(ABORT, 'a journal line needs exactly one of debit or credit')
  WHERE (NEW.debit_cents > 0) = (NEW.credit_cents > 0);
END;
