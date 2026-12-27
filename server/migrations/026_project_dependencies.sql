CREATE TABLE IF NOT EXISTS project_dependencies (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  project_id TEXT NOT NULL REFERENCES business_projects(id) ON DELETE CASCADE,
  depends_on_project_id TEXT NOT NULL REFERENCES business_projects(id) ON DELETE CASCADE,
  relation_type TEXT NOT NULL DEFAULT 'requires' CHECK (relation_type IN ('requires','informs')),
  created_by TEXT DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE(tenant_id, project_id, depends_on_project_id)
);
CREATE INDEX IF NOT EXISTS idx_projdeps_project ON project_dependencies(tenant_id, project_id);
CREATE INDEX IF NOT EXISTS idx_projdeps_depends ON project_dependencies(tenant_id, depends_on_project_id);
