-- 040: signed independent verification receipts and controller acceptance journal.
CREATE TABLE IF NOT EXISTS collaboration_verification_receipts (
  receipt_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  cycle_id TEXT NOT NULL,
  work_item_id TEXT NOT NULL DEFAULT '',
  verifier_id TEXT NOT NULL,
  issuer_id TEXT NOT NULL,
  outcome TEXT NOT NULL,
  receipt_json TEXT NOT NULL,
  payload_digest TEXT NOT NULL,
  signature TEXT NOT NULL,
  issued_at TEXT NOT NULL,
  expires_at TEXT NOT NULL DEFAULT '',
  accepted_at TEXT NOT NULL DEFAULT '',
  UNIQUE (tenant_id, payload_digest)
);
CREATE INDEX IF NOT EXISTS idx_verification_receipts_cycle ON collaboration_verification_receipts(tenant_id, cycle_id, accepted_at);
