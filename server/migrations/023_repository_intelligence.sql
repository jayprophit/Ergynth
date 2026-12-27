-- 023: repository intelligence, language symbols, dependencies and graph links.
CREATE TABLE IF NOT EXISTS repositories (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  name TEXT NOT NULL,
  provider TEXT NOT NULL DEFAULT 'local',
  source_url TEXT NOT NULL DEFAULT '',
  default_branch TEXT NOT NULL DEFAULT '',
  commit_sha TEXT NOT NULL DEFAULT '',
  licence TEXT NOT NULL DEFAULT '',
  metadata TEXT NOT NULL DEFAULT '{}',
  analysis TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(tenant_id, source_url, commit_sha)
);
CREATE TABLE IF NOT EXISTS repository_files (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  repository_id TEXT NOT NULL,
  path TEXT NOT NULL,
  language TEXT NOT NULL DEFAULT 'unknown',
  analysis_mode TEXT NOT NULL DEFAULT 'text-pattern',
  sha256 TEXT NOT NULL,
  size INTEGER NOT NULL,
  kind TEXT NOT NULL DEFAULT 'source',
  security_sensitive INTEGER NOT NULL DEFAULT 0,
  content TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL,
  UNIQUE(repository_id, path)
);
CREATE TABLE IF NOT EXISTS repository_symbols (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  repository_id TEXT NOT NULL,
  path TEXT NOT NULL,
  symbol_type TEXT NOT NULL,
  name TEXT NOT NULL,
  parent TEXT NOT NULL DEFAULT '',
  line INTEGER NOT NULL DEFAULT 0,
  signature TEXT NOT NULL DEFAULT '',
  exported INTEGER NOT NULL DEFAULT 0,
  parser_mode TEXT NOT NULL DEFAULT 'text-pattern',
  attrs TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL,
  UNIQUE(repository_id, path, symbol_type, name, line)
);
CREATE TABLE IF NOT EXISTS repository_dependencies (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  repository_id TEXT NOT NULL,
  path TEXT NOT NULL,
  ecosystem TEXT NOT NULL,
  name TEXT NOT NULL,
  spec TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'import',
  updated_at TEXT NOT NULL,
  UNIQUE(repository_id, path, ecosystem, name, kind)
);
CREATE TABLE IF NOT EXISTS repository_project_links (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  repository_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(repository_id, project_id)
);
