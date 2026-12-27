-- 018: store honest provider probe evidence (never credential values).
ALTER TABLE provider_connections ADD COLUMN auth_verified INTEGER NOT NULL DEFAULT 0;
ALTER TABLE provider_connections ADD COLUMN inference_verified INTEGER NOT NULL DEFAULT 0;
ALTER TABLE provider_connections ADD COLUMN last_status TEXT NOT NULL DEFAULT '';
ALTER TABLE provider_connections ADD COLUMN last_probe_at TEXT;
ALTER TABLE provider_connections ADD COLUMN last_probe_meta TEXT NOT NULL DEFAULT '{}';
