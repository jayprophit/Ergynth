-- 014: optional two-peer Hive Mind federation (authenticated peers, scoped
-- revocable grants, delegated tasks with duplicate prevention and reconciliation).
CREATE TABLE IF NOT EXISTS federation_peers (
  peer_id TEXT PRIMARY KEY,
  local_hive_id TEXT NOT NULL REFERENCES hive_identities(hive_id) ON DELETE CASCADE,
  remote_hive_id TEXT NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  shared_secret TEXT NOT NULL,
  capabilities TEXT NOT NULL DEFAULT '[]',
  manifest_version TEXT NOT NULL DEFAULT 'ergynth.federation/1',
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  last_seen TEXT,
  UNIQUE(local_hive_id, remote_hive_id)
);
CREATE TABLE IF NOT EXISTS federation_grants (
  id TEXT PRIMARY KEY,
  local_hive_id TEXT NOT NULL,
  peer_id TEXT NOT NULL REFERENCES federation_peers(peer_id) ON DELETE CASCADE,
  capabilities TEXT NOT NULL DEFAULT '[]',
  max_tasks INTEGER NOT NULL DEFAULT 10,
  expires_at TEXT NOT NULL,
  revoked_at TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS federation_nonces (
  peer_id TEXT NOT NULL,
  nonce TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY(peer_id, nonce)
);
CREATE TABLE IF NOT EXISTS federation_delegations (
  id TEXT PRIMARY KEY,
  local_hive_id TEXT NOT NULL,
  peer_id TEXT NOT NULL,
  direction TEXT NOT NULL CHECK(direction IN ('out','in')),
  remote_delegation_id TEXT,
  grant_id TEXT,
  capability TEXT NOT NULL,
  payload TEXT NOT NULL,
  idempotency_key TEXT,
  requester TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',
  task_id TEXT,
  approval_id TEXT,
  budget_reservation_id TEXT,
  estimated_tokens INTEGER NOT NULL DEFAULT 0,
  result TEXT,
  evidence_digest TEXT,
  error TEXT,
  expires_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(local_hive_id, peer_id, direction, idempotency_key),
  UNIQUE(local_hive_id, peer_id, direction, remote_delegation_id)
);
CREATE INDEX IF NOT EXISTS idx_fed_del_status ON federation_delegations(local_hive_id, direction, status);
