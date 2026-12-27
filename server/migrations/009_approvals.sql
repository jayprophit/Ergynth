-- 009: approval centre (risk, delegation, expiry, revocation, action binding)
CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  action TEXT NOT NULL, payload_digest TEXT NOT NULL, risk TEXT NOT NULL,
  requester TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
  approver TEXT, decided_at TEXT, expires_at TEXT, delegation TEXT,
  reason TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_approvals_tenant_status ON approvals(tenant_id, status);
