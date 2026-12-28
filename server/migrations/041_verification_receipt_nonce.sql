-- 041: bind verification receipt nonce uniqueness for replay protection.
ALTER TABLE collaboration_verification_receipts ADD COLUMN nonce TEXT NOT NULL DEFAULT '';
CREATE UNIQUE INDEX IF NOT EXISTS idx_verification_receipt_nonce
  ON collaboration_verification_receipts(tenant_id, issuer_id, nonce) WHERE nonce != '';
