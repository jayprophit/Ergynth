"""Persistent adaptive development graph (Wave 8 batch 4).

Stores project entities as durable nodes (project, requirement, file, component,
test, role, model, defect, task) with typed edges and an append-only event log.
Synchronisation is idempotent and non-destructive: removed nodes are deactivated
rather than deleted so history survives. Impact analysis follows edges.
"""
from __future__ import annotations

import hashlib
import json
import secrets

RELATIONS = ("depends_on", "implements", "tests", "verifies", "blocks", "generates",
             "replaces", "integrates_with", "owned_by", "derived_from", "supersedes")
KINDS = ("project", "goal", "requirement", "component", "file", "test", "role", "model",
         "provider", "defect", "decision", "evidence", "version", "task", "deployment", "agent")


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _key(prefix: str, value: str) -> str:
    return prefix + ":" + str(value)[:300]


def _event(conn, tenant_id, project_id, event, detail=None):
    conn.execute("INSERT INTO dev_graph_events (id, tenant_id, project_id, at, event, detail) VALUES (?,?,?,?,?,?)",
                 ("dge_" + secrets.token_hex(8), tenant_id, project_id, _now(), event,
                  json.dumps(detail or {}, sort_keys=True)[:4000]))


def _upsert_node(conn, tenant_id, project_id, node_key, kind, name, attrs, now):
    existing = conn.execute("SELECT * FROM dev_graph_nodes WHERE project_id = ? AND node_key = ?",
                            (project_id, node_key)).fetchone()
    attrs_s = json.dumps(attrs, sort_keys=True)
    if existing is None:
        conn.execute("INSERT INTO dev_graph_nodes (id, tenant_id, project_id, node_key, kind, name, attrs, revision, active, created_at, updated_at) "
                     "VALUES (?,?,?,?,?,?,?,1,1,?,?)",
                     ("dgn_" + secrets.token_hex(8), tenant_id, project_id, node_key, kind, name[:300], attrs_s, now, now))
        return 1
    changed = existing["name"] != name[:300] or existing["attrs"] != attrs_s or existing["kind"] != kind or existing["active"] != 1
    rev = int(existing["revision"]) + (1 if changed else 0)
    if changed:
        conn.execute("UPDATE dev_graph_nodes SET kind=?, name=?, attrs=?, revision=?, active=1, updated_at=? WHERE id=?",
                     (kind, name[:300], attrs_s, rev, now, existing["id"]))
    return 1 if changed else 0


# Repository and knowledge sync own these namespaces, including their
# outgoing links to the project. Project edits rebuild only project data.
_EXTERNAL_KEYS = "('kb','repo','refile','retest','symbol','dependency')"


def _set_edges(conn, tenant_id, project_id, edges, now):
    conn.execute("DELETE FROM dev_graph_edges WHERE project_id = ? AND tenant_id = ? "
                 "AND substr(src_key, 1, instr(src_key, ':') - 1) NOT IN " + _EXTERNAL_KEYS,
                 (project_id, tenant_id))
    seen = set()
    for src, rel, dst, attrs in edges:
        if rel not in RELATIONS or src == dst:
            continue
        tup = (src, rel, dst)
        if tup in seen:
            continue
        seen.add(tup)
        conn.execute("INSERT INTO dev_graph_edges (id, tenant_id, project_id, src_key, dst_key, relation, attrs, created_at) "
                     "VALUES (?,?,?,?,?,?,?,?)",
                     ("dge_" + secrets.token_hex(8), tenant_id, project_id, src, dst, rel,
                      json.dumps(attrs or {}, sort_keys=True), now))


def sync_project(conn, tenant_id: str, project_id: str, *, files: dict | None = None,
                 requirements: list | None = None, plan: list | None = None, team: list | None = None,
                 provenance: dict | None = None, reason: str = "sync", changed_paths: list | None = None) -> dict:
    now = _now()
    proj = conn.execute("SELECT name, kind, status, checkpoint, digest, requirements, plan, team FROM creation_projects "
                        "WHERE id = ? AND tenant_id = ?", (project_id, tenant_id)).fetchone()
    if proj is None:
        raise ValueError("creation project not found for graph sync")
    files = files if files is not None else {}
    if requirements is None:
        try: requirements = json.loads(proj["requirements"] or "[]")
        except ValueError: requirements = []
    if plan is None:
        try: plan = json.loads(proj["plan"] or "[]")
        except ValueError: plan = []
    if team is None:
        try: team = json.loads(proj["team"] or "[]")
        except ValueError: team = []
    nodes = {"project": ("project", proj["name"], {"kind": proj["kind"], "status": proj["status"],
                                                    "checkpoint": int(proj["checkpoint"]), "digest": proj["digest"]})}
    edges = []
    # requirements (prefer persisted blocks)
    blocks = conn.execute("SELECT block_key, name, evidence FROM creation_blocks WHERE project_id = ? AND tenant_id = ? AND kind = 'requirement'",
                          (project_id, tenant_id)).fetchall()
    req_items = [(b["block_key"], b["name"], b["evidence"]) for b in blocks] or [
        (r.get("id", "req"), r.get("text", ""), json.dumps(r)) for r in requirements if isinstance(r, dict)]
    req_nodes = []
    for rid, text, ev in req_items:
        key = _key("req", rid)
        nodes[key] = ("requirement", str(text)[:200], {"block_key": rid, "evidence": ev if isinstance(ev, str) else json.dumps(ev)})
        edges.append((key, "owned_by", "project", {}))
        req_nodes.append((key, str(text).lower()))
    # files + components + tests
    file_keys = []
    components = set()
    for path, content in sorted(files.items()):
        content = str(content)
        key = _key("file", path)
        attrs = {"path": path, "size": len(content), "sha256": hashlib.sha256(content.encode()).hexdigest()[:16],
                 "extension": path.rsplit(".", 1)[-1] if "." in path else ""}
        nodes[key] = ("file", path, attrs)
        edges.append(("project", "generates", key, {}))
        file_keys.append((key, path, content))
        parts = path.split("/")
        if len(parts) > 1:
            comp = parts[0]
        elif path.endswith((".html", ".css", ".js")):
            comp = "frontend"
        else:
            comp = "root"
        components.add(comp)
        base = parts[-1].lower()
        is_test = ("test" in base and base.endswith(".py")) or base.endswith(("_test.py", ".spec.js", ".test.js"))
        if is_test:
            tkey = _key("test", path)
            nodes[tkey] = ("test", path, {"path": path, "framework": "unittest" if base.endswith(".py") else "other"})
            edges.append(("project", "generates", tkey, {}))
            target = "project"
            if base.endswith(".py") and any(p.endswith("app.py") or p.endswith(".py") for _, p, _ in file_keys if p != path):
                target = next(k for k, p, _ in file_keys if p.endswith("app.py")) if any(p.endswith("app.py") for _, p, _ in file_keys) else "project"
            edges.append((tkey, "tests", target, {}))
            if any("ai_provider" in base or path.endswith("test_app.py") for _ in [0]):
                edges.append((tkey, "verifies", "project", {}))
    for comp in sorted(components):
        ckey = _key("component", comp)
        nodes[ckey] = ("component", comp, {"name": comp})
        edges.append(("project", "integrates_with", ckey, {}))
        for fkey, path, _ in file_keys:
            if (comp == "root" and "/" not in path) or path.startswith(comp + "/"):
                edges.append((fkey, "depends_on", ckey, {}))
    # deterministic file -> requirement implement links (keyword + primary entry fallback)
    for key, path, content in file_keys:
        if path.endswith(("test_app.py",)) or "test" in path.rsplit("/", 1)[-1].lower():
            continue
        low = (path + " " + content).lower()
        matched = [rk for rk, txt in req_nodes if any(w in low for w in txt.split() if len(w) > 4)]
        if not matched and req_nodes and path.endswith(("index.html", "app.py", "app.js")):
            matched = [rk for rk, _ in req_nodes[:2]]
        for rk in matched[:4]:
            edges.append((key, "implements", rk, {"matching": "keyword"}))
    # roles, plan phases, provenance
    for t in team:
        if isinstance(t, dict) and t.get("role"):
            rkey = _key("role", t["role"])
            nodes[rkey] = ("role", t["role"], {"mode": t.get("mode", ""), "ai_executed": bool(t.get("ai_executed"))})
            edges.append((rkey, "integrates_with", "project", {}))
    for p in plan:
        if isinstance(p, dict) and p.get("phase"):
            tkey = _key("task", p["phase"])
            nodes[tkey] = ("task", p["phase"], {"status": p.get("status", "pending")})
            edges.append(("project", "depends_on", tkey, {}))
            if p.get("status") not in ("done", "ready"):
                edges.append((tkey, "blocks", "project", {}))
    if isinstance(provenance, dict):
        prov = provenance.get("provider")
        model = provenance.get("model")
        if model:
            mkey = _key("model", "%s:%s" % (prov or "unknown", model))
            nodes[mkey] = ("model", str(model), {"provider": prov, "simulated": bool(provenance.get("simulated"))})
            edges.append((mkey, "generates", "project", {"ai_executed": bool(provenance.get("ai_executed"))}))
    changed = 0
    for node_key, (kind, name, attrs) in nodes.items():
        changed += _upsert_node(conn, tenant_id, project_id, node_key, kind, name, attrs, now)
    conn.execute("UPDATE dev_graph_nodes SET active = 0, updated_at = ? WHERE project_id = ? AND tenant_id = ? "
                 f"AND substr(node_key, 1, instr(node_key, ':') - 1) NOT IN {_EXTERNAL_KEYS} "
                 "AND node_key NOT IN (%s)" %
                 ",".join("?" for _ in nodes), [now, project_id, tenant_id] + list(nodes.keys()))
    _set_edges(conn, tenant_id, project_id, edges, now)
    _event(conn, tenant_id, project_id, "sync", {"reason": reason, "changed_paths": sorted(changed_paths or []),
                                                   "nodes": len(nodes), "edges": len(edges), "changed_nodes": changed})
    return {"project_id": project_id, "nodes": len(nodes), "edges": len(edges), "changed_nodes": changed}


def record_defect(conn, tenant_id: str, project_id: str, defect_key: str, message: str,
                  files: list | None = None, severity: str = "error") -> dict:
    now = _now()
    dkey = _key("defect", defect_key)
    nodes = {"project": ("project", project_id, {})}
    _upsert_node(conn, tenant_id, project_id, dkey, "defect", str(message)[:200],
                 {"message": str(message)[:1000], "severity": severity, "files": sorted(files or [])}, now)
    edges = [(dkey, "blocks", "project", {"severity": severity})]
    for path in files or []:
        fkey = _key("file", path)
        if conn.execute("SELECT 1 FROM dev_graph_nodes WHERE project_id = ? AND node_key = ?", (project_id, fkey)).fetchone():
            edges.append((dkey, "derived_from", fkey, {}))
    for src, rel, dst, attrs in edges:
        conn.execute("INSERT OR IGNORE INTO dev_graph_edges (id, tenant_id, project_id, src_key, dst_key, relation, attrs, created_at) "
                     "VALUES (?,?,?,?,?,?,?,?)",
                     ("dge_" + secrets.token_hex(8), tenant_id, project_id, src, dst, rel, json.dumps(attrs), now))
    _event(conn, tenant_id, project_id, "defect_recorded", {"defect_key": dkey, "message": str(message)[:300],
                                                             "files": sorted(files or []), "severity": severity})
    return {"defect_key": dkey, "severity": severity, "blocks_project": True}


def get_graph(conn, tenant_id: str, project_id: str, include_inactive: bool = False) -> dict:
    proj = conn.execute("SELECT id FROM creation_projects WHERE id = ? AND tenant_id = ?", (project_id, tenant_id)).fetchone()
    if proj is None:
        raise ValueError("creation project not found")
    q = "SELECT * FROM dev_graph_nodes WHERE project_id = ? AND tenant_id = ?" + ("" if include_inactive else " AND active = 1") + " ORDER BY kind, node_key"
    nodes = []
    for r in conn.execute(q, (project_id, tenant_id)).fetchall():
        try: attrs = json.loads(r["attrs"])
        except ValueError: attrs = {}
        nodes.append({"key": r["node_key"], "kind": r["kind"], "name": r["name"], "attrs": attrs,
                      "revision": r["revision"], "active": bool(r["active"]), "updated_at": r["updated_at"]})
    edges = []
    for r in conn.execute("SELECT * FROM dev_graph_edges WHERE project_id = ? AND tenant_id = ? ORDER BY relation, src_key",
                          (project_id, tenant_id)).fetchall():
        try: attrs = json.loads(r["attrs"])
        except ValueError: attrs = {}
        edges.append({"src": r["src_key"], "relation": r["relation"], "dst": r["dst_key"], "attrs": attrs})
    events = []
    for r in conn.execute("SELECT at, event, detail FROM dev_graph_events WHERE project_id = ? AND tenant_id = ? ORDER BY id DESC LIMIT 100",
                          (project_id, tenant_id)).fetchall():
        try: detail = json.loads(r["detail"])
        except ValueError: detail = {}
        events.append({"at": r["at"], "event": r["event"], "detail": detail})
    counts = {}
    for n in nodes:
        counts[n["kind"]] = counts.get(n["kind"], 0) + 1
    return {"project_id": project_id, "nodes": nodes, "edges": edges, "counts": counts, "events": events,
            "persistent": True, "history_preserved": True}


def impact(conn, tenant_id: str, project_id: str, changed_paths: list) -> dict:
    """Change impact analysis following typed graph edges; also proposes next tasks."""
    g = get_graph(conn, tenant_id, project_id)
    changed = sorted({str(p) for p in changed_paths if isinstance(p, str) and p})
    ckeys = {_key("file", p) for p in changed}
    affected_tests, affected_reqs, affected_components = set(), set(), set()
    for e in g["edges"]:
        if e["dst"] in ckeys:
            if e["relation"] == "tests":
                affected_tests.add(e["src"])
            if e["relation"] == "depends_on":
                affected_components.add(e["dst"])
        if e["src"] in ckeys and e["relation"] == "implements":
            affected_reqs.add(e["dst"])
        if e["src"] in ckeys and e["relation"] == "depends_on" and e["dst"].startswith("component:"):
            affected_components.add(e["dst"])
    # component changes imply its files/tests are affected
    for comp in list(affected_components):
        for e in g["edges"]:
            if e["dst"] == comp and e["relation"] == "depends_on" and e["src"].startswith("file:"):
                ckeys.add(e["src"])
        for e in g["edges"]:
            if e["src"].startswith("test:") and e["dst"] in ckeys:
                affected_tests.add(e["src"])
    risk = "high" if affected_reqs or affected_tests else ("medium" if changed else "low")
    next_tasks = []
    for t in sorted(affected_tests):
        next_tasks.append({"task": "run_test", "target": t[5:]})
    for r in sorted(affected_reqs):
        next_tasks.append({"task": "revalidate_requirement", "target": r[4:]})
    if not next_tasks and changed:
        next_tasks.append({"task": "rerun_project_tests", "target": project_id})
    return {"project_id": project_id, "changed_paths": changed, "affected_files": sorted(ckeys),
            "affected_tests": sorted(affected_tests), "affected_requirements": sorted(affected_reqs),
            "affected_components": sorted(affected_components), "risk": risk,
            "next_tasks": next_tasks, "requires_retest": bool(affected_tests or affected_reqs or changed)}
