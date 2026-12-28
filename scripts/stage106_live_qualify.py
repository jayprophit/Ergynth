#!/usr/bin/env python3
"""Stage 106 live qualification: genuine multi-agent native-tool engineering team.

Reads OPENCODE_GO_API_KEY only from the process environment and never records it.
"""
import json, os, sys, tempfile, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("POLSIA_LIVE_INFERENCE", "1")
from server import ai_teams, ai_tools, creation, db, engineering_teams as et, file_mutation, provider_manager as PM


def main():
    ev = {"schema": "ergynth.stage106.autonomous-teams/1", "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
          "credential_value_recorded": False, "spend_gbp": 0, "qualified": False}
    if not os.environ.get("OPENCODE_GO_API_KEY"):
        print(json.dumps({"ok": False, "error": "OPENCODE_GO_API_KEY not present"})); return 2
    td = tempfile.TemporaryDirectory(); path = os.path.join(td.name, "stage106.db")
    try:
        d = db.Database(path); d.migrate(); c = d.connect()
        tenant = "tn_q"
        c.execute("INSERT INTO tenants (id,name) VALUES (?,?)", (tenant, "Stage106"))
        c.execute("INSERT INTO tenant_budgets (tenant_id,token_limit,usd_limit) VALUES (?,?,?)", (tenant, 900000, 0))
        c.commit()
        PM.add_connection(c, tenant, name="Go", kind="opencode_go", model="gpt-5.6-luna", key_env="OPENCODE_GO_API_KEY")
        proj = creation.create_project(c, tenant, "Stage106 Team Project", "Create a tenant isolated documentation website",
                                       kind="website", idempotency_key="stage106-team")
        pid = proj["project_id"]
        buggy = "def add(a, b):\n    return a - b\n"
        fixed = "def add(a, b):\n    return a + b\n"
        test_src = ("import unittest\nimport feature\n\nclass FeatureTests(unittest.TestCase):\n"
                    "    def test_add(self):\n        self.assertEqual(feature.add(2, 3), 5)\n")
        file_mutation.create_file(c, tenant, pid, "feature.py", buggy)
        file_mutation.create_file(c, tenant, pid, "test_feature.py", test_src)
        before = creation.get_project(c, tenant, pid)
        before_version = max(v["version"] for v in creation.list_versions(c, tenant, pid))
        ev["baseline"] = {"project_id": pid, "version": before_version,
                          "files": sorted(before["files"].keys()), "feature_buggy": before["files"]["feature.py"] == buggy}
        # Prove the initial genuine defect: failing Python test.
        reg0 = ai_tools.build_project_registry(c, tenant, pid, slim=False)
        pre = reg0.invoke("project.run_python_tests", {}, granted=["creation.test"], tenant_id=tenant,
                          context={"stage": "baseline"})["output"]
        ev["baseline_test"] = {k: pre.get(k) for k in ("passed", "tests_run", "failures", "errors")}
        goal = ("Fix the real defect in feature.py so add(a, b) returns a + b. Also update feature.py only; "
                "test_feature.py already defines the failing acceptance test. Use native project tools: inspect files, "
                "read feature.py and test_feature.py, apply a patch using expected_digest, run Python tests, inspect actual failures. "
                "Plan dependencies so requirements_analyst runs first, backend_engineer depends on analyst, test_engineer depends "
                "on backend_engineer, and after the test task schedule independent_reviewer and independent_verifier as two "
                "separate tasks that both depend on test_engineer so they can run concurrently. Reviewers must inspect actual "
                "evidence and report honestly. Keep the final team minimal (5-6 tasks).")
        specialist = {"requirements_analyst": "glm-5.3-flash", "requirements_agent": "glm-5.3-flash",
                      "backend_engineer": "glm-5.3-flash", "developer": "glm-5.3-flash",
                      "test_engineer": "deepseek-v4.1-flash-fast",
                      "independent_reviewer": "gpt-5.6-luna", "independent_verifier": "gpt-5.6-luna"}
        out = et.run_native_engineering_team(
            c, tenant, goal, project_id=pid,
            registry_factory=lambda conn: ai_tools.build_project_registry(conn, tenant, pid, slim=False),
            connection_factory=lambda: db.Database(path).connect(),
            orchestrator_model="gpt-5.6-luna", specialist_models=specialist,
            verifier_model="gpt-5.6-luna", parallel=True, max_tasks=6, max_concurrency=2,
            max_steps=7, max_tokens=800, timeout=90.0, lease_seconds=20.0)
        after = creation.get_project(c, tenant, pid)
        ev["team"] = {"run_id": out["run_id"], "status": out["status"], "completed": out["completed"],
                      "execution_mode": out["execution_mode"], "orchestrator": out["orchestrator"],
                      "tasks": [{"idx": t["idx"], "role": t["role"], "status": t["status"], "provider": t.get("provider"),
                                 "model": t.get("model"), "worker_id": t.get("worker_id"),
                                 "started_at": t.get("started_at"), "finished_at": t.get("finished_at"),
                                 "duration_ms": t.get("duration_ms"),
                                 "tool_calls": t.get("tool_calls"), "error": t.get("error"),
                                 "deliverable": (t.get("deliverable") or "")[:500]} for t in out["tasks"]],
                      "evidence": out["evidence"]}
        # Actual outcome verification after multi-agent changes.
        reg1 = ai_tools.build_project_registry(c, tenant, pid, slim=False)
        post = reg1.invoke("project.run_python_tests", {}, granted=["creation.test"], tenant_id=tenant,
                           context={"stage": "post-team"})["output"]
        ev["post_team_test"] = {k: post.get(k) for k in ("passed", "tests_run", "failures", "errors")}
        ev["feature_fixed"] = "return a + b" in after["files"].get("feature.py", "")
        ev["changed_paths"] = sorted(k for k in after["files"] if after["files"].get(k) != before["files"].get(k))
        all_calls = [call for t in out["tasks"] for call in (t.get("tool_calls") or [])]
        ev["tool_summary"] = {"total": len(all_calls), "executed": sum(1 for x in all_calls if x.get("executed")),
                              "receipts_verified": sum(1 for x in all_calls if x.get("receipt_verified")),
                              "tools": sorted({x.get("tool") for x in all_calls if x.get("tool")})}
        ev["database"] = {"runs": c.execute("SELECT COUNT(*) FROM ai_team_runs WHERE tenant_id=?", (tenant,)).fetchone()[0],
                          "tasks_done": c.execute("SELECT COUNT(*) FROM ai_team_tasks WHERE tenant_id=? AND status='done'", (tenant,)).fetchone()[0],
                          "leases_completed": c.execute("SELECT COUNT(*) FROM team_agent_leases WHERE tenant_id=? AND status='completed'", (tenant,)).fetchone()[0],
                          "messages": c.execute("SELECT COUNT(*) FROM team_agent_messages WHERE tenant_id=?", (tenant,)).fetchone()[0],
                          "team_memory": c.execute("SELECT COUNT(*) FROM team_agent_memory WHERE tenant_id=? AND scope='team'", (tenant,)).fetchone()[0]}
        # Rollback to baseline version and verify exact original state.
        restored = creation.restore_version(c, tenant, pid, before_version)
        rolled = creation.get_project(c, tenant, pid)
        ev["rollback"] = {"restored_from": before_version, "new_version": restored.get("version"),
                          "original_files_restored": all(rolled["files"].get(k) == v for k, v in before["files"].items()),
                          "feature_buggy_again": rolled["files"].get("feature.py") == buggy}
        ev["models_used"] = sorted({t.get("model") for t in out["tasks"] if t.get("model")} | {out["orchestrator"].get("model")})
        ev["provider"] = "opencode_go"
        required_roles = {"requirements_analyst", "backend_engineer", "test_engineer", "independent_reviewer", "independent_verifier"}
        roles_done = {t["role"] for t in out["tasks"] if t["status"] == "done"}
        ev["qualified"] = bool(out["completed"] and before["files"]["feature.py"] == buggy and not pre.get("passed")
                               and post.get("passed") and post.get("tests_run", 0) > 0 and ev["feature_fixed"]
                               and "feature.py" in ev["changed_paths"] and ev["tool_summary"]["executed"] >= 2
                               and ev["tool_summary"]["receipts_verified"] >= 2
                               and ev["team"]["evidence"]["peak_overlap"] >= 2 and ev["rollback"]["original_files_restored"]
                               and ev["rollback"]["feature_buggy_again"] and required_roles <= roles_done)
    except Exception as exc:
        ev["error"] = type(exc).__name__ + ": " + str(exc)[:500]
    finally:
        try: td.cleanup()
        except Exception: pass
    os.makedirs(os.path.join(ROOT, "docs", "evidence"), exist_ok=True)
    with open(os.path.join(ROOT, "docs", "evidence", "stage106-autonomous-teams.json"), "w") as fh:
        json.dump(ev, fh, indent=2, sort_keys=True); fh.write("\n")
    print(json.dumps({"qualified": ev.get("qualified"), "error": ev.get("error"),
                      "status": ev.get("team", {}).get("status"), "peak_overlap": ev.get("team", {}).get("evidence", {}).get("peak_overlap"),
                      "tasks": [(t.get("role"), t.get("status"), t.get("model"), t.get("provider")) for t in ev.get("team", {}).get("tasks", [])],
                      "feature_fixed": ev.get("feature_fixed"), "post_test": ev.get("post_team_test"),
                      "rollback": ev.get("rollback")}, sort_keys=True))
    return 0 if ev.get("qualified") else 1


if __name__ == "__main__":
    raise SystemExit(main())
