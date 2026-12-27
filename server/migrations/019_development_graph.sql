-- 019: persistent adaptive development graph (nodes, typed edges, events).
CREATE TABLE IF NOT EXISTS dev_graph_nodes (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  node_key TEXT NOT NULL,
  kind TEXT NOT NULL,
  name TEXT NOT NULL,
  attrs TEXT NOT NULL DEFAULT '{}',
  revision INTEGER NOT NULL DEFAULT 1,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(project_id, node_key)
);
CREATE INDEX IF NOT EXISTS idx_dev_graph_nodes_project ON dev_graph_nodes(project_id, kind);
CREATE TABLE IF NOT EXISTS dev_graph_edges (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  src_key TEXT NOT NULL,
  dst_key TEXT NOT NULL,
  relation TEXT NOT NULL,
  attrs TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  UNIQUE(project_id, src_key, dst_key, relation)
);
CREATE INDEX IF NOT EXISTS idx_dev_graph_edges_project ON dev_graph_edges(project_id, src_key);
CREATE TABLE IF NOT EXISTS dev_graph_events (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  at TEXT NOT NULL,
  event TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_dev_graph_events_project ON dev_graph_events(project_id, id);
