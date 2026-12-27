-- 021: universal document ingestion, building-block registry and knowledge graph links.
CREATE TABLE IF NOT EXISTS knowledge_documents (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  title TEXT NOT NULL,
  source_name TEXT NOT NULL,
  source_type TEXT NOT NULL,
  version TEXT NOT NULL DEFAULT '1',
  sha256 TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  extraction_method TEXT NOT NULL,
  limitations TEXT NOT NULL DEFAULT '[]',
  metadata TEXT NOT NULL DEFAULT '{}',
  content TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(tenant_id, source_name, sha256)
);
CREATE INDEX IF NOT EXISTS idx_knowledge_documents_tenant ON knowledge_documents(tenant_id, created_at);
CREATE TABLE IF NOT EXISTS knowledge_chunks (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  document_id TEXT NOT NULL,
  idx INTEGER NOT NULL,
  text TEXT NOT NULL,
  location TEXT NOT NULL DEFAULT '',
  sha256 TEXT NOT NULL,
  UNIQUE(document_id, idx)
);
CREATE TABLE IF NOT EXISTS knowledge_blocks (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  document_id TEXT NOT NULL,
  entity_type TEXT NOT NULL,
  name TEXT NOT NULL,
  description TEXT NOT NULL,
  source_location TEXT NOT NULL DEFAULT '',
  source_version TEXT NOT NULL DEFAULT '1',
  content_sha256 TEXT NOT NULL,
  provenance TEXT NOT NULL DEFAULT 'explicit-source',
  confidence REAL NOT NULL DEFAULT 1.0,
  licence TEXT NOT NULL DEFAULT '',
  verification_state TEXT NOT NULL DEFAULT 'unverified',
  implementation_state TEXT NOT NULL DEFAULT 'not-implemented',
  attrs TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(document_id, entity_type, name, source_location)
);
CREATE INDEX IF NOT EXISTS idx_knowledge_blocks_tenant ON knowledge_blocks(tenant_id, entity_type);
CREATE TABLE IF NOT EXISTS knowledge_relationships (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  src_block TEXT NOT NULL,
  dst_block TEXT NOT NULL,
  relation TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 1.0,
  attrs TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  UNIQUE(src_block, dst_block, relation)
);
CREATE TABLE IF NOT EXISTS knowledge_conflicts (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  block_a TEXT NOT NULL,
  block_b TEXT NOT NULL,
  kind TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open',
  created_at TEXT NOT NULL,
  UNIQUE(tenant_id, block_a, block_b, kind)
);
CREATE TABLE IF NOT EXISTS knowledge_graph_links (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  block_id TEXT NOT NULL,
  node_key TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(project_id, block_id)
);
