"""Genuine provider-backed Hive engineering teams (Wave 8 batch 5).

An orchestrator model plans role tasks; specialist models execute them through
server.ai_runtime (zero-spend capable connections only). Runs and each role
task are persisted with actual provider/model/worker/duration/usage evidence.
Sequential and parallel dispatch are labelled honestly; independent
verification is only claimed when the verifier identity differs from all
producer identities.
"""
from __future__ import annotations

import concurrent.futures, hashlib, json, secrets, time

from . import ai_runtime, dev_graph, provider_manager as pm

ROLES = {
    "chief_architect": "Design architecture, components, interfaces and trade-offs.",
    "research_agent": "Research constraints and state evidence/uncertainty.",
    "requirements_agent": "Turn goals into testable requirements and acceptance criteria.",
    "planning_agent": "Create sequenced, dependency-aware delivery plans.",
    "frontend_engineer": "Design frontend structure, accessibility and interaction details.",
    "backend_engineer": "Design backend APIs, validation and business logic.",
    "database_engineer": "Design schema, constraints, migrations and persistence.",
    "ai_engineer": "Design provider/model use, evaluation and safety controls.",
    "security_engineer": "Identify threats and concrete security controls.",
    "uiux_designer": "Describe usable, accessible interface flows.",
    "scientific_researcher": "Apply scientific rigour, provenance and uncertainty.",
    "test_engineer": "Design independent tests and regression checks.",
    "repair_agent": "Diagnose defects and propose bounded repairs.",
    "independent_verifier": "Independently verify deliverables against acceptance criteria.",
    "documentation_agent": "Produce concise user and operator documentation.",
    "deployment_agent": "Design deployment, health checks and rollback.",
}
PLAN_ROLES = [r for r in ROLES if r != "independent_verifier"]
ROLE_KEYWORDS = (("architect", "chief_architect"), ("backend", "backend_engineer"), ("frontend", "frontend_engineer"),
                 ("database", "database_engineer"), ("security", "security_engineer"), ("test", "test_engineer"),
                 ("research", "research_agent"), ("requirement", "requirements_agent"), ("plan", "planning_agent"),
                 ("design", "uiux_designer"), ("ui", "uiux_designer"), ("repair", "repair_agent"),
                 ("doc", "documentation_agent"), ("deploy", "deployment_agent"), ("verify", "independent_verifier"),
                 ("verif", "independent_verifier"), ("ai", "ai_engineer"), ("scien", "scientific_researcher"))


def normalise_role(raw) -> str:
    key = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    if key in ROLES:
        return key
    for word, role in ROLE_KEYWORDS:
        if word in key:
            return role
    return "planning_agent"


class TeamError(ValueError):
    pass


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _usage_add(total, usage):
    for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
        v = usage.get(k) if isinstance(usage.get(k), int) else 0
        total[k] = total.get(k, 0) + v


def model_capabilities(conn, tenant_id: str, probe: bool = False) -> dict:
    """Report known zero-spend connection/model capabilities dynamically."""
    out = []
    for c in pm.list_connections(conn, tenant_id):
        if c["revoked_at"] or not c["enabled"] or c["kind"] == "mock":
            continue
        entry = {"connection_id": c["id"], "kind": c["kind"], "model": c["model"], "status": c["status"],
                 "credential_reference_present": c["credential_reference_present"],
                 "billing_class": "subscription" if c["kind"] == "opencode_go" else "unknown",
                 "zero_spend_capable": c["kind"] == "opencode_go",
                 "capabilities": {"structured_output": True if c["kind"] == "opencode_go" else None,
                                  "multi_turn": True if c["kind"] == "opencode_go" else None,
                                  "tools": None, "streaming": None},
                 "measured": c.get("last_probe") or {}}
        out.append(entry)
    return {"connections": out, "note": "Capabilities are observed/declared cautiously; unprobed fields are null, never assumed."}


def run_team(conn, tenant_id: str, goal: str, *, project_id: str = "", orchestrator_model: str | None = None,
             specialist_models: dict | None = None, parallel: bool = False, max_tasks: int = 5,
             independent_verification: bool = True) -> dict:
    goal = str(goal or "").strip()
    if len(goal) < 10 or len(goal) > 4000:
        raise TeamError("goal must be 10-4000 characters")
    max_tasks = max(1, min(int(max_tasks), 8))
    specialist_models = dict(specialist_models or {})
    run_id = "atr_" + secrets.token_hex(8)
    created = _now()
    plan_schema = {"type": "object", "required": ["summary", "tasks"],
                   "properties": {"summary": {"type": "string"},
                                  "tasks": {"type": "array", "maxItems": max_tasks,
                                            "items": {"type": "object", "required": ["role", "task", "depends_on"],
                                                      "properties": {"role": {"type": "string"},
                                                                     "task": {"type": "string"},
                                                                     "depends_on": {"type": "array", "items": {"type": "integer"}}}}}},
                   "additionalProperties": False}
    try:
        plan_out = ai_runtime.chat(conn, tenant_id,
            [{"role": "user", "content": "Goal: %s\nPlan up to %d specialist tasks. Use distinct roles. depends_on references earlier task indexes only." % (goal, max_tasks)}],
            system="You are the Ergynth Hive main orchestrator. Return ONLY strict JSON {summary, tasks}. Roles must be from the allowed enum. No prose.",
            model=orchestrator_model, max_tokens=1800, timeout=120, json_schema=plan_schema)
    except Exception as exc:
        raise TeamError("orchestrator planning failed: " + str(exc)[:300]) from exc
    plan = plan_out["structured"]
    tasks = plan.get("tasks", [])[:max_tasks]
    if not tasks:
        raise TeamError("orchestrator returned no tasks")
    for t in tasks:
        t["planned_role"] = t.get("role", "")
        t["role"] = normalise_role(t.get("role"))
    usage_total = {}; orch_usage = plan_out.get("usage") or {}
    _usage_add(usage_total, orch_usage)
    with conn:
        conn.execute("INSERT INTO ai_team_runs (id, tenant_id, project_id, goal, status, orchestrator_provider, orchestrator_model, execution_mode, plan, created_at, updated_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (run_id, tenant_id, project_id, goal, "running", plan_out.get("provider", ""),
                      plan_out.get("model", ""), "parallel-provider-dispatch" if parallel else "sequential-provider-dispatch",
                      json.dumps(plan, sort_keys=True), created, created))
        for i, t in enumerate(tasks):
            role = t["role"]
            model = specialist_models.get(role) or orchestrator_model or plan_out.get("model")
            conn.execute("INSERT INTO ai_team_tasks (id, run_id, tenant_id, idx, role, title, depends_on, provider, model, worker_id, status) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,'pending')",
                         ("att_" + secrets.token_hex(8), run_id, tenant_id, i, role, str(t.get("task", ""))[:500],
                          json.dumps([x for x in t.get("depends_on", []) if isinstance(x, int) and 0 <= x < i]),
                          "opencode_go", str(model or ""), "aiworker-" + secrets.token_hex(4)))
    task_rows = conn.execute("SELECT * FROM ai_team_tasks WHERE run_id = ? ORDER BY idx", (run_id,)).fetchall()
    results = {}
    deliverable_schema = {"type": "object", "required": ["deliverable"], "additionalProperties": True}

    def as_text(v):
        if isinstance(v, str): return v
        if isinstance(v, list): return "\n".join(as_text(x) for x in v)
        if isinstance(v, dict): return json.dumps(v, sort_keys=True)
        return "" if v is None else str(v)

    def as_list(v):
        if isinstance(v, list): return [as_text(x) for x in v]
        if v in (None, ""): return []
        return [as_text(v)]

    def call_role(row, dependency_context):
        model = row["model"] or None
        started = _now(); t0 = time.time()
        try:
            system = "You are the Ergynth Hive %s agent. %s Be concise, concrete and honest about uncertainty. Return ONLY strict JSON {deliverable, assumptions, risks}." % (row["role"], ROLES.get(row["role"], ""))
            ac = tasks[row["idx"]].get("acceptance_criteria", "")
            if isinstance(ac, list): ac = "; ".join(str(x) for x in ac)
            user = "Goal: %s\nTask: %s\nAcceptance criteria: %s\n%s" % (
                goal, row["title"], str(ac)[:1200], dependency_context)
            out = ai_runtime.chat(conn, tenant_id, [{"role": "user", "content": user}], system=system,
                                  model=model, max_tokens=1200, timeout=120, json_schema=deliverable_schema)
            raw = out["structured"]
            structured = {"deliverable": as_text(raw.get("deliverable"))[:12000],
                          "assumptions": as_list(raw.get("assumptions"))[:20],
                          "risks": as_list(raw.get("risks"))[:20]}
            return {"ok": True, "row_id": row["id"], "provider": out.get("provider"), "model": out.get("model"),
                    "usage": out.get("usage") or {}, "structured": structured, "simulated": out.get("simulated"),
                    "started_at": started, "finished_at": _now(), "duration_ms": int((time.time() - t0) * 1000)}
        except Exception as exc:
            return {"ok": False, "row_id": row["id"], "error": type(exc).__name__ + ": " + str(exc)[:300],
                    "provider": "opencode_go", "model": model or "", "usage": {},
                    "started_at": started, "finished_at": _now(), "duration_ms": int((time.time() - t0) * 1000)}

    def completed_deps(row):
        deps = json.loads(row["depends_on"] or "[]")
        ctx = []
        for d in deps:
            r = results.get(d)
            if r and r.get("ok"):
                ctx.append("Dependency %d (%s): %s" % (d, tasks[d].get("role"), r["structured"].get("deliverable", "")[:1200]))
        return "\n".join(ctx)

    # sequential waves are always dependency-safe; parallel only within a ready batch
    pending = [r for r in task_rows]
    while pending:
        ready = [r for r in pending if all(int(d) in results and results[int(d)].get("ok") for d in json.loads(r["depends_on"] or "[]"))]
        blocked = [r for r in pending if any(int(d) in results and not results[int(d)].get("ok") for d in json.loads(r["depends_on"] or "[]"))]
        for r in blocked:
            results[r["idx"]] = {"ok": False, "row_id": r["id"], "error": "dependency failed", "provider": "opencode_go", "model": r["model"], "usage": {}}
            with conn:
                conn.execute("UPDATE ai_team_tasks SET status='blocked', error='dependency failed', finished_at=? WHERE id=?", (_now(), r["id"]))
            pending.remove(r)
        if not ready:
            break
        if parallel and len(ready) > 1:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(3, len(ready))) as pool:
                futs = {pool.submit(call_role, r, completed_deps(r)): r for r in ready}
                for fut in concurrent.futures.as_completed(futs):
                    r = futs[fut]; res = fut.result(); results[r["idx"]] = res
        else:
            for r in ready:
                res = call_role(r, completed_deps(r)); results[r["idx"]] = res
        for r in ready:
            res = results[r["idx"]]
            _usage_add(usage_total, res.get("usage") or {})
            with conn:
                if res.get("ok"):
                    conn.execute("UPDATE ai_team_tasks SET status='completed', provider=?, model=?, result=?, error='', started_at=?, finished_at=?, duration_ms=? WHERE id=?",
                                 (res.get("provider", ""), res.get("model", ""), json.dumps(res["structured"], sort_keys=True),
                                  res["started_at"], res["finished_at"], res["duration_ms"], r["id"]))
                else:
                    conn.execute("UPDATE ai_team_tasks SET status='failed', provider=?, model=?, error=?, started_at=?, finished_at=?, duration_ms=? WHERE id=?",
                                 (res.get("provider", ""), res.get("model", ""), res.get("error", "")[:500],
                                  res.get("started_at", ""), res.get("finished_at", ""), res.get("duration_ms", 0), r["id"]))
            pending.remove(r)

    producers = [(v.get("provider"), v.get("model")) for v in results.values() if v.get("ok")]
    producers_models = [(v.get("provider"), v.get("model")) for v in results.values() if v.get("ok")]
    verification = None
    if independent_verification and producers:
        ver_model = specialist_models.get("independent_verifier") or orchestrator_model or plan_out.get("model")
        vschema = {"type": "object", "required": ["verified", "summary", "issues"], "additionalProperties": True}
        try:
            vout = ai_runtime.chat(conn, tenant_id,
                [{"role": "user", "content": "Goal: %s\nDeliverables:\n%s\nIndependently check acceptance. Flag gaps honestly." % (
                    goal, "\n\n".join("Role %s: %s" % (tasks[i]["role"], results[i]["structured"].get("deliverable", "")[:1500])
                                       for i in sorted(results) if results[i].get("ok")))}],
                system="You are an independent verification agent. Return strict JSON {verified, summary, issues}. Do not rubber-stamp.",
                model=ver_model, max_tokens=900, timeout=120, json_schema=vschema)
            _usage_add(usage_total, vout.get("usage") or {})
            identity = (vout.get("provider"), vout.get("model"))
            distinct = all(identity != p for p in producers)
            vraw = vout["structured"]
            vval = vraw.get("verified")
            verified_bool = vval if isinstance(vval, bool) else str(vval).strip().lower() in ("true", "yes", "1", "verified", "pass")
            vsummary = vraw.get("summary")
            vsummary = vsummary if isinstance(vsummary, str) else json.dumps(vsummary)
            vissues = vraw.get("issues")
            if not isinstance(vissues, list): vissues = [vissues] if vissues else []
            verification = {"verified": verified_bool, "summary": vsummary[:1000],
                            "issues": [str(x)[:400] for x in vissues[:10]],
                            "provider": identity[0], "model": identity[1], "usage": vout.get("usage") or {},
                            "independent_identity": distinct,
                            "shared_dependency": not distinct,
                            "note": ("distinct provider/model identity" if distinct else
                                     "same provider/model as a producer; shared dependency means not fully independent")}
        except Exception as exc:
            verification = {"verified": False, "summary": "verification failed", "issues": [str(exc)[:300]],
                            "independent_identity": False, "shared_dependency": True}
    completed = sum(1 for v in results.values() if v.get("ok"))
    status = "completed" if completed == len(task_rows) else ("partial" if completed else "failed")
    evidence = {"run_id": run_id, "goal_sha256": "sha256:" + hashlib.sha256(goal.encode()).hexdigest(),
                "execution_mode": "parallel-provider-dispatch" if parallel else "sequential-provider-dispatch",
                "tasks_total": len(task_rows), "tasks_completed": completed, "usage_total": usage_total,
                "producer_identities": sorted({"%s/%s" % (p, m) for p, m in producers_models}),
                "verification": verification,
                "independence_claimed": bool(verification and verification.get("independent_identity") and verification.get("verified")),
                "no_background_execution_claim": True}
    result = {"summary": plan.get("summary", ""), "tasks": [
        {"idx": i, "role": tasks[i]["role"], "status": results.get(i, {}).get("ok"), "model": results.get(i, {}).get("model"),
         "provider": results.get(i, {}).get("provider"), "deliverable": (results.get(i, {}).get("structured") or {}).get("deliverable"),
         "error": results.get(i, {}).get("error")} for i in range(len(tasks))],
        "verification": verification}
    updated = _now()
    with conn:
        conn.execute("UPDATE ai_team_runs SET status=?, result=?, evidence=?, updated_at=? WHERE id=?",
                     (status, json.dumps(result, sort_keys=True), json.dumps(evidence, sort_keys=True), updated, run_id))
        if project_id:
            conn.execute("INSERT INTO dev_graph_events (id, tenant_id, project_id, at, event, detail) VALUES (?,?,?,?,?,?)",
                         ("dge_" + secrets.token_hex(8), tenant_id, project_id, updated, "ai_team_run",
                          json.dumps({"run_id": run_id, "status": status, "tasks": len(tasks), "verification": bool(verification)}, sort_keys=True)))
    return {"run_id": run_id, "status": status, "orchestrator": {"provider": plan_out.get("provider"), "model": plan_out.get("model"), "usage": orch_usage},
            "plan": plan, "tasks": result["tasks"], "verification": verification, "evidence": evidence}


def get_run(conn, tenant_id: str, run_id: str) -> dict:
    r = conn.execute("SELECT * FROM ai_team_runs WHERE id = ? AND tenant_id = ?", (run_id, tenant_id)).fetchone()
    if r is None:
        raise TeamError("team run not found")
    out = dict(r)
    for k in ("plan", "result", "evidence"):
        try: out[k] = json.loads(out[k] or "{}")
        except ValueError: out[k] = {}
    tasks = []
    for t in conn.execute("SELECT * FROM ai_team_tasks WHERE run_id = ? ORDER BY idx", (run_id,)).fetchall():
        d = dict(t)
        try: d["result"] = json.loads(d["result"] or "{}")
        except ValueError: d["result"] = {}
        tasks.append(d)
    out["tasks_detail"] = tasks
    return out


def list_runs(conn, tenant_id: str, limit: int = 50) -> list[dict]:
    rows = conn.execute("SELECT id, goal, status, orchestrator_provider, orchestrator_model, execution_mode, created_at FROM ai_team_runs WHERE tenant_id = ? ORDER BY rowid DESC LIMIT ?",
                        (tenant_id, max(1, min(int(limit), 200)))).fetchall()
    return [dict(r) for r in rows]
