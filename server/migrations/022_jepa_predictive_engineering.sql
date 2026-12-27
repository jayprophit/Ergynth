-- 022: durable predictive-engineering records (standalone Ergynth; Genesis interface later).
CREATE TABLE IF NOT EXISTS world_model_predictions (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  model_version TEXT NOT NULL DEFAULT 'ergynth.predictive/1',
  action_type TEXT NOT NULL,
  input_state TEXT NOT NULL DEFAULT '{}',
  candidate_actions TEXT NOT NULL DEFAULT '[]',
  predicted TEXT NOT NULL DEFAULT '{}',
  uncertainty REAL NOT NULL DEFAULT 0.5,
  predicted_at TEXT NOT NULL,
  actual TEXT NOT NULL DEFAULT '{}',
  error REAL,
  status TEXT NOT NULL DEFAULT 'predicted' CHECK(status IN ('predicted','evaluated','discarded'))
);
CREATE INDEX IF NOT EXISTS idx_world_model_predictions_project ON world_model_predictions(tenant_id, project_id, predicted_at);
