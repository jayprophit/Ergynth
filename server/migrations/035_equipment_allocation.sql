-- 035: equipment allocation availability, reservations, conflicts and audit history.
CREATE TABLE IF NOT EXISTS equipment_states (
  tenant_id TEXT NOT NULL,
  equipment_id TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('available','maintenance','unavailable','damaged')),
  updated_at TEXT NOT NULL,
  PRIMARY KEY (tenant_id, equipment_id)
);
CREATE TABLE IF NOT EXISTS equipment_reservations (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  equipment_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  starts_at INTEGER NOT NULL,
  ends_at INTEGER NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('active','cancelled','released','expired')),
  idempotency_key TEXT NOT NULL,
  created_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (tenant_id, idempotency_key),
  CHECK (ends_at > starts_at)
);
CREATE INDEX IF NOT EXISTS idx_equipment_reservations_window ON equipment_reservations(tenant_id, equipment_id, status, starts_at, ends_at);
CREATE TABLE IF NOT EXISTS equipment_allocation_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL,
  equipment_id TEXT NOT NULL,
  reservation_id TEXT NOT NULL DEFAULT '',
  event TEXT NOT NULL,
  detail_json TEXT NOT NULL DEFAULT '{}',
  actor TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_equipment_alloc_events ON equipment_allocation_events(tenant_id, equipment_id, id);
