"""Autonomous engineering pipeline (Wave 8 batch 7).

Connects AI team planning, graph task leasing, validated project tools,
versioned source mutation, tests, defect handling, artifact-based verification
and rollback in an isolated project workspace. Never executes shell commands and
never modifies protected security/budget/acceptance files.
"""
from __future__ import annotations

import hashlib, json, secrets

from . import ai_teams, ai_tools, ai_runtime, creation, dev_graph, file_mutation, graph_executor as gx, tools


def _sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(str(text).encode()).hexdigest()


def seed_workspace_project(conn, tenant_id: str, name: str, idea: str, files: dict) -> dict:
    if not isinstance(files, dict) or not files or "index.html" not in files and not any(p.endswith(".py") for p in files):
        raise creation.CreationError("workspace files must be a non-empty mapping")
    files = {str(k).lstrip("./"): str(v) for k, v in files.items()}
    pid = "cp_" + secrets.token_hex(8)
    digest = creation._digest_files(files)
    requirements = [{"id": "SD1", "text": "Isolated workspace baseline preserved", "status": "implemented"}]
    plan = [{"phase": "requirements", "status": "done"}, {"phase": "build", "status": "done"},
            {"phase": "test", "status": "pending"}]
    team = [{"role": "ai-orchestrator", "mode": "provider-backed-ai", "ai_executed": True}]
    with creation._write(conn):
        conn.execute("INSERT INTO creation_projects (id, tenant_id, name, idea, kind, autonomy, status, requirements, plan, team, files, checkpoint, digest, idempotency_key, created_at, updated_at) "
                     "VALUES (?,?,?,?,'workspace',4,'built',?,?,?,?,1,?,?,?,?)",
                     (pid, tenant_id, name[:120], idea[:4000], json.dumps(requirements), json.dumps(plan),
                      json.dumps(team), json.dumps(files, sort_keys=True), digest, "selfdev:" + pid,
                      creation._now(), creation._now()))
        creation._record_version_in_tx(conn, pid, tenant_id, 1, files, digest, "Isolated workspace baseline")
        creation._seed_blocks_in_tx(conn, pid, tenant_id, requirements, plan, team)
        creation._sync_graph(conn, tenant_id, pid, files=files, requirements=requirements, plan=plan, team=team,
                             reason="selfdev_seeded")
    return {"project_id": pid, "checkpoint": 1, "digest": digest, "files": files}


def _invoke_tests(reg, tenant_id: str, project_id: str) -> dict:
    try:
        inv = reg.invoke("project.run_python_tests", {}, granted=["creation.test"], tenant_id=tenant_id,
                         context={"project_id": project_id, "phase": "test"})
        return inv["output"]
    except Exception as exc:
        return {"passed": False, "tests_run": 0, "errors": 1, "failures": 0,
                "output": type(exc).__name__ + ": " + str(exc)[:300], "execution_environment": "temporary-directory-in-process"}


def run_self_development(conn, tenant_id: str, name: str, goal: str, files: dict, *,
                         model: str = "gpt-5.6-luna", verifier_model: str = "glm-5.3-flash",
                         max_tool_steps: int = 10, max_repairs: int = 1) -> dict:
    goal = str(goal or "").strip()
    if len(goal) < 10:
        raise creation.CreationError("goal must be at least 10 characters")
    seeded = seed_workspace_project(conn, tenant_id, name, goal, files)
    pid = seeded["project_id"]
    baseline_files = seeded["files"]
    baseline_tests = _invoke_tests(ai_tools.build_project_registry(conn, tenant_id, pid, slim=True), tenant_id, pid)
    worker = "selfdev-" + secrets.token_hex(4)
    tasks = gx.enqueue_tasks(conn, tenant_id, pid, tasks=[
        {"task_key": "selfdev:implement", "kind": "ai_implement_goal", "target": "source", "priority": 100, "max_attempts": 2},
        {"task_key": "selfdev:verify", "kind": "ai_verify_goal", "target": "verification", "priority": 90, "max_attempts": 1}])
    # 1. AI team plans the bounded change
    team_plan = None
    try:
        team = ai_teams.run_team(conn, tenant_id,
            "Plan a minimal, testable implementation of this bounded change: %s. Existing files: %s. "
            "Return concrete implementation and test guidance only; do not include credentials." % (goal, sorted(files)),
            project_id=pid, orchestrator_model=model,
            specialist_models={"backend_engineer": [model], "test_engineer": [model]},
            parallel=False, max_tasks=2, independent_verification=False)
        team_plan = {"run_id": team["run_id"], "status": team["status"],
                     "tasks": [{"role": t["role"], "model": t["model"], "status": t["status"],
                                "deliverable": (t.get("deliverable") or "")[:1200]} for t in team["tasks"]],
                     "usage_total": team["evidence"]["usage_total"]}
        plan_context = "\n".join(t.get("deliverable") or "" for t in team["tasks"])
    except Exception as exc:
        team_plan = {"status": "failed", "error": type(exc).__name__ + ": " + str(exc)[:300]}
        plan_context = ""
    # 2. lease implementation task
    impl_task = gx.lease_task(conn, tenant_id, pid, worker, kinds=["ai_implement_goal"], ttl_seconds=600)
    if impl_task is None:
        raise creation.CreationError("could not lease implementation graph task")
    reg = ai_tools.build_project_registry(conn, tenant_id, pid, slim=True)
    impl_prompt = (
        "Use project tools to implement this change: %s "
        "Call project.list_files, project.read_file (copy output.expected_digest), project.apply_patch or project.create_file. "
        "You MUST add or update unittest test files covering the new behaviour/acceptance criteria, then call project.run_python_tests. "
        "Only after the new tests execute and pass, return final. Call ONE tool per turn. No secrets." % goal)
    tool_loop = ai_tools.run_tool_loop(conn, tenant_id, pid, impl_prompt, model=model,
                                       granted=["creation.read", "creation.write", "creation.test"],
                                       registry=reg, max_steps=max_tool_steps, max_tokens=1200, timeout=90)
    tests_after = _invoke_tests(reg, tenant_id, pid)
    repair_loops = []
    if not tests_after.get("passed"):
        for attempt in range(1, max(0, int(max_repairs)) + 1):
            repair_prompt = (
                "Repair the implementation/test failure. Tests output: %s\nEarlier tool steps: %s\n"
                "Call ONE tool per turn with compact JSON. Use project.read_file, project.apply_patch/create_file, then project.run_python_tests. "
                "Do not weaken assertions to hide bugs. Finish with a concise report." %
                (str(tests_after.get("output", ""))[:1800],
                 json.dumps([{"tool": s.get("tool"), "executed": s.get("executed"), "error": s.get("error")}
                             for s in tool_loop.get("tool_calls", [])], sort_keys=True)[:1500]))
            rep_loop = ai_tools.run_tool_loop(conn, tenant_id, pid, repair_prompt, model=model,
                                              granted=["creation.read", "creation.write", "creation.test"],
                                              registry=reg, max_steps=6, max_tokens=1200, timeout=90)
            repair_loops.append({"attempt": attempt, "completed": rep_loop.get("completed"),
                                 "tool_calls": [{"tool": s.get("tool"), "executed": s.get("executed")} for s in rep_loop.get("tool_calls", [])]})
            tests_after = _invoke_tests(reg, tenant_id, pid)
            if tests_after.get("passed"):
                break
    # 3. diff against baseline (version 1 vs latest)
    proj = creation.get_project(conn, tenant_id, pid)
    latest = int(proj["checkpoint"])
    diff = file_mutation.compare_versions(conn, tenant_id, pid, 1, latest) if latest > 1 else {"changed_paths": [], "diffs": {}}
    changed = diff["changed_paths"]
    impl_passed = bool(changed and tests_after.get("passed"))
    impl_complete = gx.complete_task(conn, tenant_id, pid, impl_task["id"], worker, {
        "changed_paths": changed, "tests": {k: tests_after.get(k) for k in ("tests_run", "failures", "errors", "passed", "output_sha256", "execution_environment")},
        "tool_steps": len(tool_loop.get("steps", [])), "repairs": len(repair_loops),
        "planning_run": (team_plan or {}).get("run_id")}, passed=impl_passed,
        error="" if impl_passed else "no source change or tests failed")
    # 4. verification with real artifacts
    artifacts = {
        "requirement": goal, "changed_paths": changed,
        "diffs": {p: {"before_sha256": d["before_sha256"], "after_sha256": d["after_sha256"],
                      "diff": d["diff"][:4000]} for p, d in diff.get("diffs", {}).items()},
        "baseline_tests": {k: baseline_tests.get(k) for k in ("tests_run", "passed", "failures", "errors")},
        "tests_after": {k: tests_after.get(k) for k in ("tests_run", "passed", "failures", "errors", "output_sha256", "execution_environment")},
        "known_limitations": ["execution in temporary directory in-process, not OS-level containment",
                              "isolated workspace copy; production repository not modified"],
        "producer": {"provider": "opencode_go", "model": model, "worker": worker, "mode": "structured-tool-selection"}}
    producer_identities = [("opencode_go", model)]
    verification = ai_teams.verify_artifacts(conn, tenant_id, goal, artifacts,
                                             acceptance_criteria="Source change present, tests pass, no protected files modified; artifacts support the claim.",
                                             model=verifier_model, producer_identities=producer_identities)
    verify_task = gx.lease_task(conn, tenant_id, pid, worker, kinds=["ai_verify_goal"], ttl_seconds=300)
    verification_complete = None
    if verify_task is not None:
        verification_complete = gx.complete_task(conn, tenant_id, pid, verify_task["id"], worker,
                                                 {"verification": verification, "artifacts_sha256": verification.get("artifacts_digest")},
                                                 passed=bool(verification.get("verified") and impl_passed),
                                                 error="" if verification.get("verified") else "verification did not accept artifacts")
    # 5. rollback qualification: restore baseline as a new version
    rollback = {"performed": False}
    if latest > 1:
        restored = creation.restore_version(conn, tenant_id, pid, 1)
        proj2 = creation.get_project(conn, tenant_id, pid)
        rollback = {"performed": True, "restored_from": 1, "new_version": restored["version"],
                    "verified": proj2["files"] == baseline_files,
                    "baseline_digest": _sha(json.dumps(baseline_files, sort_keys=True)),
                    "final_digest": _sha(json.dumps(proj2["files"], sort_keys=True)),
                    "history_versions": [v["version"] for v in creation.list_versions(conn, tenant_id, pid)]}
    # 6. development graph status after sync
    graph = dev_graph.get_graph(conn, tenant_id, pid)
    return {"project_id": pid, "goal": goal, "production_repository_modified": False,
            "workspace": "isolated creation project", "baseline": {"files": sorted(baseline_files), "digest": seeded["digest"],
                                                                     "tests": {k: baseline_tests.get(k) for k in ("tests_run", "passed", "failures", "errors")}},
            "planning_team": team_plan,
            "implementation": {
                "passed": impl_passed, "completion": impl_complete,
                "changed_paths": changed, "diffs": diff.get("diffs", {}),
                "tests_after": {k: tests_after.get(k) for k in ("tests_run", "failures", "errors", "passed", "output_sha256", "execution_environment", "output")},
                "repair_loops": repair_loops,
                "tool_loop": {"completed": tool_loop.get("completed"), "mode": tool_loop.get("mode"),
                              "native_tool_calling": tool_loop.get("native_tool_calling"),
                              "steps": [{"type": s.get("type"), "tool": s.get("tool"), "executed": s.get("executed"),
                                         "error": s.get("error") or s.get("tool_error"), "step": s.get("step")}
                                        for s in tool_loop.get("steps", [])],
                              "answer": (tool_loop.get("answer") or "")[:1200]},
                "usage_total": tool_loop.get("usage_total", {})},
            "verification": verification, "verification_task": verification_complete,
            "rollback": rollback,
            "graph": {"counts": graph["counts"], "nodes": len(graph["nodes"]), "edges": len(graph["edges"]),
                      "task_states": [{"task_key": t["task_key"], "status": t["status"], "attempts": t["attempts"]} for t in gx.list_tasks(conn, tenant_id, pid)]},
            "ok": bool(impl_passed and verification.get("verified") and rollback.get("verified"))}
