"""Project dependency graph helpers (SQLite stdlib, tenant-scoped)."""
import time, uuid


def _now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def _project_exists(conn, tenant_id, project_id):
    row = conn.execute("SELECT 1 FROM business_projects WHERE id=? AND tenant_id=?", (project_id, tenant_id)).fetchone()
    return row is not None


def _edges(conn, tenant_id, reverse=False):
    col = "depends_on_project_id" if reverse else "project_id"
    other = "project_id" if reverse else "depends_on_project_id"
    rows = conn.execute(
        "SELECT %s, %s FROM project_dependencies WHERE tenant_id=? AND relation_type='requires'" % (col, other),
        (tenant_id,)).fetchall()
    out = {}
    for a, b in rows:
        out.setdefault(a, set()).add(b)
    return out


def _closure(edges, start):
    seen, stack = set(), [start]
    while stack:
        node = stack.pop()
        for nxt in edges.get(node, ()):
            if nxt not in seen:
                seen.add(nxt); stack.append(nxt)
    seen.discard(start)
    return sorted(seen)


def detect_cycle(conn, tenant_id, project_id, depends_on_project_id):
    return project_id in _closure(_edges(conn, tenant_id), depends_on_project_id)


def add_dependency(conn, tenant_id, project_id, depends_on_project_id, relation_type='requires', actor=''):
    started = False
    if not conn.in_transaction:
        conn.execute('BEGIN IMMEDIATE'); started = True
    try:
        if relation_type not in ('requires', 'informs'):
            raise ValueError('relation_type must be requires or informs')
        if not _project_exists(conn, tenant_id, project_id):
            raise LookupError('project not found: %s' % project_id)
        if not _project_exists(conn, tenant_id, depends_on_project_id):
            raise LookupError('project not found: %s' % depends_on_project_id)
        if project_id == depends_on_project_id:
            raise ValueError('self-dependency not allowed')
        dup = conn.execute("SELECT 1 FROM project_dependencies WHERE tenant_id=? AND project_id=? AND depends_on_project_id=?",
                           (tenant_id, project_id, depends_on_project_id)).fetchone()
        if dup:
            raise ValueError('duplicate dependency')
        if relation_type == 'requires' and detect_cycle(conn, tenant_id, project_id, depends_on_project_id):
            raise ValueError('dependency would create a cycle')
        dep_id = str(uuid.uuid4()); now = _now()
        conn.execute("INSERT INTO project_dependencies (id, tenant_id, project_id, depends_on_project_id, relation_type, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
                     (dep_id, tenant_id, project_id, depends_on_project_id, relation_type, actor, now))
        return {'id': dep_id, 'tenant_id': tenant_id, 'project_id': project_id, 'depends_on_project_id': depends_on_project_id,
                'relation_type': relation_type, 'created_by': actor, 'created_at': now}
    except Exception:
        if started: conn.rollback()
        raise


def remove_dependency(conn, tenant_id, project_id, depends_on_project_id):
    cur = conn.execute("DELETE FROM project_dependencies WHERE tenant_id=? AND project_id=? AND depends_on_project_id=?",
                       (tenant_id, project_id, depends_on_project_id))
    if cur.rowcount == 0:
        raise LookupError('dependency not found')
    return True


def list_dependencies(conn, tenant_id, project_id):
    cur = conn.execute("SELECT id, project_id, depends_on_project_id, relation_type, created_by, created_at FROM project_dependencies WHERE tenant_id=? AND project_id=? ORDER BY created_at, id", (tenant_id, project_id))
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def prerequisites(conn, tenant_id, project_id):
    return _closure(_edges(conn, tenant_id), project_id)


def dependents(conn, tenant_id, project_id):
    return _closure(_edges(conn, tenant_id, reverse=True), project_id)


def topo_order(conn, tenant_id, project_ids=None):
    edges = _edges(conn, tenant_id)
    if project_ids is not None:
        nodes = set(project_ids)
        pending = list(nodes)
        while pending:
            for d in edges.get(pending.pop(), ()):
                if d not in nodes:
                    nodes.add(d); pending.append(d)
    else:
        nodes = set(edges)
        for deps in edges.values():
            nodes |= deps
    order, done, visiting = [], set(), set()
    def visit(n):
        if n in done: return
        if n in visiting: raise ValueError('cycle detected')
        visiting.add(n)
        for d in sorted(edges.get(n, ())):
            visit(d)
        visiting.discard(n); done.add(n); order.append(n)
    for n in sorted(nodes): visit(n)
    return order


def blocked_status(conn, tenant_id):
    statuses = {r[0]: r[1] for r in conn.execute("SELECT id, status FROM business_projects WHERE tenant_id=?", (tenant_id,)).fetchall()}
    ok = ('delivered', 'complete'); blocked = {}
    for pid, dep in conn.execute("SELECT project_id, depends_on_project_id FROM project_dependencies WHERE tenant_id=? AND relation_type='requires'", (tenant_id,)).fetchall():
        if statuses.get(dep) not in ok:
            blocked.setdefault(pid, []).append(dep)
    return blocked


def enforcement_decision(conn, tenant_id, project_id, target_status='in_progress', *, mode='advisory'):
    """Return the dependency gate decision for a project status transition.

    All graph and status lookups deliberately include the tenant, since project
    identifiers are only unique within a tenant's dependency domain.
    """
    if mode not in ('advisory', 'enforced'):
        raise ValueError('mode must be advisory or enforced')
    if not target_status:
        raise ValueError('target_status must be non-empty')
    if not _project_exists(conn, tenant_id, project_id):
        raise LookupError('project not found: %s' % project_id)

    # _edges is tenant-scoped and _closure includes every transitive requires
    # prerequisite, not merely the project's direct edges.
    requires = _closure(_edges(conn, tenant_id), project_id)
    statuses = {
        row[0]: row[1]
        for row in conn.execute(
            'SELECT id, status FROM business_projects WHERE tenant_id=?',
            (tenant_id,)
        ).fetchall()
    }
    complete = ('delivered', 'complete')
    blocking = []
    for prerequisite in requires:
        status = statuses.get(prerequisite, 'missing')
        if status not in complete:
            blocking.append({'project_id': prerequisite, 'status': status})
    blocking.sort(key=lambda item: item['project_id'])

    informational = sorted({row[0] for row in conn.execute(
        "SELECT depends_on_project_id FROM project_dependencies "
        "WHERE tenant_id=? AND project_id=? AND relation_type='informs'",
        (tenant_id, project_id)
    ).fetchall()})

    reasons = [
        'Prerequisite %s has status %s and is not complete.' %
        (item['project_id'], item['status'])
        for item in blocking
    ]
    return {
        'mode': mode,
        'allowed': mode == 'advisory' or not blocking,
        'project_id': project_id,
        'target_status': target_status,
        'blocking': blocking,
        'informational': informational,
        'reasons': reasons,
    }
