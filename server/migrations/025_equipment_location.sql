CREATE TABLE IF NOT EXISTS equipment_locations (
  tenant_id TEXT NOT NULL,
  equipment_id TEXT NOT NULL,
  name TEXT NOT NULL,
  location TEXT NOT NULL,
  latitude REAL,
  longitude REAL,
  updated_by TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL,
  PRIMARY KEY (tenant_id, equipment_id),
  FOREIGN KEY (tenant_id) REFERENCES tenants(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS equipment_location_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL,
  equipment_id TEXT NOT NULL,
  location TEXT NOT NULL,
  latitude REAL,
  longitude REAL,
  changed_by TEXT NOT NULL DEFAULT '',
  changed_at TEXT NOT NULL,
  FOREIGN KEY (tenant_id, equipment_id) REFERENCES equipment_locations(tenant_id, equipment_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_elh_equipment ON equipment_location_history(tenant_id, equipment_id);
