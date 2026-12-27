-- 027: durable provider-native function calling history and capability evidence.
CREATE TABLE IF NOT EXISTS native_tool_runs (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  project_id TEXT NOT NULL DEFAULT '',
  provider_kind TEXT,
  model TEXT,
  connection_id TEXT,
  native_protocol TEXT,
  tool_choice TEXT,
  parallel_requested INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL,
  completed INTEGER NOT NULL DEFAULT 0,
  simulated INTEGER NOT NULL DEFAULT 0,
  steps INTEGER NOT NULL DEFAULT 0,
  tool_calls INTEGER NOT NULL DEFAULT 0,
  usage_json TEXT NOT NULL DEFAULT '{}',
  evidence_digest TEXT,
  error TEXT,
  metadata_json TEXT NOT NULL DEFAULT '{}',
  started_at TEXT NOT NULL,
  finished_at TEXT
);
CREATE TABLE IF NOT EXISTS native_tool_calls (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  step INTEGER NOT NULL,
  provider_call_id TEXT,
  tool TEXT,
  capability TEXT,
  arguments_digest TEXT,
  permission_decision TEXT NOT NULL,
  executed INTEGER NOT NULL DEFAULT 0,
  duplicate INTEGER NOT NULL DEFAULT 0,
  execution_mode TEXT,
  receipt_json TEXT,
  receipt_verified INTEGER NOT NULL DEFAULT 0,
  evidence_digest TEXT,
  result_digest TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY (run_id) REFERENCES native_tool_runs(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_native_tool_calls_run ON native_tool_calls(run_id, step);
CREATE INDEX IF NOT EXISTS idx_native_tool_runs_tenant ON native_tool_runs(tenant_id, started_at);
CREATE TABLE IF NOT EXISTS model_tool_capabilities (
  tenant_id TEXT NOT NULL,
  connection_id TEXT NOT NULL,
  provider_kind TEXT NOT NULL,
  model TEXT NOT NULL,
  state TEXT NOT NULL,
  native_protocol TEXT,
  streaming_tools INTEGER NOT NULL DEFAULT 0,
  parallel_tools INTEGER NOT NULL DEFAULT 0,
  evidence_digest TEXT,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (tenant_id, connection_id, model)
);
