-- Durable, privacy-preserving receipts for tenant data erasure and restore operations.
CREATE TABLE IF NOT EXISTS tenant_erasure_receipts (
  id TEXT PRIMARY KEY,
  tenant_id_hash TEXT NOT NULL,
  tables_cleared INTEGER NOT NULL,
  rows_deleted INTEGER NOT NULL,
  counts_json TEXT NOT NULL,
  receipt_sha256 TEXT NOT NULL,
  requested_by TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
