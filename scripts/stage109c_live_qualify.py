#!/usr/bin/env python3
"""Stage 109C: genuine AI-directed bounded engineering task through run_native_engineering_team.

Task (isolated DB-backed fixture project):
  the CI workflow file ``ci/migration_guard.yml`` lacks the explicit migration-guard
  validation step, and a real Python test asserts that the step is present while the
  existing test step is preserved. The multi-model engineering team must inspect the
  files, patch only ``ci/migration_guard.yml``, run the tests and produce evidence.

Credentials are read from OPENCODE_GO_API_KEY only; the value is never recorded.
Live execution is reported honestly: if the provider is unavailable the evidence
records the actual error and ``qualified`` stays false.
"""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("POLSIA_LIVE_INFERENCE", "1")

from server import ai_tools, creation, db, engineering_teams as et, file_mutation, provider_manager as PM  # noqa: E402

WORKFLOW_BEFORE = """name: migrations
on: [push]
jobs:
  guard:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Run tests
        run: python3 -m unittest discover
"""

CHECK_SCRIPT = """#!/usr/bin/env python3
import json


def _write_evidence(ev):
    os.makedirs(os.path.join(ROOT, "docs", "evidence"), exist_ok=True)
    with open(os.path.join(ROOT, "docs", "evidence", "stage109c-ai-engineering.json"), "w") as fh:
        json.dump(ev, fh, indent=2, sort_keys=True)
        fh.write("\n")

def main():
    print(json.dumps({"ok": True, "count": 34, "duplicates": []}))
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
"""

TEST_SOURCE = """import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CiGuardTests(unittest.TestCase):
    def test_workflow_has_migration_guard_step(self):
        text = open(os.path.join(ROOT, "ci", "migration_guard.yml"), encoding="utf-8").read()
        self.assertIn("python3 tools/check_migrations.py", text)

    def test_workflow_preserves_existing_test_step(self):
        text = open(os.path.join(ROOT, "ci", "migration_guard.yml"), encoding="utf-8").read()
        self.assertIn("python3 -m unittest discover", text)
"""


def main():
    ev = {"schema": "ergynth.stage109c.ai-engineering/1",
          "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
          "credential_value_recorded": False, "spend_gbp": 0, "qualified": False,
          "task": "add explicit migration-guard validation step to ci/migration_guard.yml",
          "review_assurance": "L3_same_family (same provider OpenCode Go; not independent verification)"}
    needed = "OPENROUTER_API_KEY" if os.environ.get("STAGE109C_PROVIDER", "opencode_go").lower() == "openrouter" else "OPENCODE_GO_API_KEY"
    if not os.environ.get(needed):
        ev["status"] = "BLOCKED_CREDENTIAL"
        ev["blocker"] = {"code": "BLOCKED_CREDENTIAL", "missing_env": needed,
                         "detail": "provider credential not present in this execution environment; no value recorded",
                         "remediation": "configure repository/environment secret or run in an environment holding the authorised credential"}
        _write_evidence(ev)
        print(json.dumps(ev["blocker"], sort_keys=True))
        return 2
    td = tempfile.TemporaryDirectory()
    path = os.path.join(td.name, "stage109c.db")
    try:
        d = db.Database(path); d.migrate(); c = d.connect()
        tenant = "tn_109c"
        c.execute("INSERT INTO tenants (id,name) VALUES (?,?)", (tenant, "Stage109C"))
        c.execute("INSERT INTO tenant_budgets (tenant_id,token_limit,usd_limit) VALUES (?,?,?)", (tenant, 900000, 0))
        c.commit()
        provider_mode = os.environ.get("STAGE109C_PROVIDER", "opencode_go").strip().lower()
        if provider_mode == "openrouter":
            orch_model = os.environ.get("STAGE109C_ORCH_MODEL", "z-ai/glm-5.3:free")
            impl_model = os.environ.get("STAGE109C_IMPL_MODEL", "z-ai/glm-5.3:free")
            test_model = os.environ.get("STAGE109C_TEST_MODEL", "nvidia/nemotron-3.5-lightning:free")
            rev_model = os.environ.get("STAGE109C_REVIEW_MODEL", "nvidia/nemotron-3-ultra-550b-a55b:free")
            PM.add_connection(c, tenant, name="OpenRouter", kind="openrouter", model=orch_model, key_env="OPENROUTER_API_KEY")
        else:
            orch_model, impl_model, test_model, rev_model = "gpt-5.6-luna", "glm-5.3-flash", "deepseek-v4.1-flash-fast", "gpt-5.6-luna"
            PM.add_connection(c, tenant, name="Go", kind="opencode_go", model=orch_model, key_env="OPENCODE_GO_API_KEY")
        ev["provider_mode"] = provider_mode
        proj = creation.create_project(c, tenant, "Stage109C CI Guard", "Add migration guard validation to CI workflow",
                                       kind="website", idempotency_key="stage109c-project")
        pid = proj["project_id"]
        file_mutation.create_file(c, tenant, pid, "ci/migration_guard.yml", WORKFLOW_BEFORE)
        file_mutation.create_file(c, tenant, pid, "tools/check_migrations.py", CHECK_SCRIPT)
        file_mutation.create_file(c, tenant, pid, "tests/test_ci_guard.py", TEST_SOURCE)
        before = creation.get_project(c, tenant, pid)
        before_version = max(v["version"] for v in creation.list_versions(c, tenant, pid))
        ev["baseline"] = {"project_id": pid, "version": before_version,
                          "files": sorted(before["files"].keys()),
                          "guard_step_present": "python3 tools/check_migrations.py" in before["files"]["ci/migration_guard.yml"]}
        reg0 = ai_tools.build_project_registry(c, tenant, pid, slim=False)
        pre = reg0.invoke("project.run_python_tests", {}, granted=["creation.test"], tenant_id=tenant,
                          context={"stage": "baseline"})["output"]
        ev["baseline_test"] = {k: pre.get(k) for k in ("passed", "tests_run", "failures", "errors")}
        goal = ("The CI workflow ci/migration_guard.yml is missing the explicit migration guard step and the test "
                "tests/test_ci_guard.py fails because of it. Fix it so both tests pass: add a step that runs "
                "'python3 tools/check_migrations.py' to ci/migration_guard.yml while keeping the existing "
                "'python3 -m unittest discover' test step intact. Edit ONLY ci/migration_guard.yml; do not modify "
                "the tests or tools/check_migrations.py. Use native project tools: list files, read ci/migration_guard.yml "
                "and tests/test_ci_guard.py, apply a patch using the exact expected_digest from read_file, then run "
                "project.run_python_tests and confirm the report. Plan dependencies: requirements_analyst first, "
                "backend_engineer depends on analyst, test_engineer depends on backend_engineer, then "
                "independent_reviewer and independent_verifier both depend on test_engineer and can run concurrently. "
                "Reviewers must inspect the actual diff and evidence and report honestly. Keep the team minimal (5-6 tasks).")
        specialist = {"requirements_analyst": impl_model, "requirements_agent": impl_model,
                      "backend_engineer": impl_model, "developer": impl_model,
                      "test_engineer": test_model,
                      "independent_reviewer": rev_model, "independent_verifier": rev_model}
        out = et.run_native_engineering_team(
            c, tenant, goal, project_id=pid,
            registry_factory=lambda conn: ai_tools.build_project_registry(conn, tenant, pid, slim=False),
            connection_factory=lambda: db.Database(path).connect(),
            orchestrator_model=orch_model, specialist_models=specialist,
            verifier_model=rev_model, parallel=True, max_tasks=6, max_concurrency=2,
            max_steps=7, max_tokens=800, timeout=90.0, lease_seconds=20.0)
        after = creation.get_project(c, tenant, pid)
        ev["team"] = {
            "run_id": out["run_id"], "status": out["status"], "completed": out["completed"],
            "execution_mode": out["execution_mode"], "orchestrator": out["orchestrator"],
            "tasks": [{"idx": t["idx"], "role": t["role"], "status": t["status"], "provider": t.get("provider"),
                       "model": t.get("model"), "worker_id": t.get("worker_id"),
                       "started_at": t.get("started_at"), "finished_at": t.get("finished_at"),
                       "duration_ms": t.get("duration_ms"), "tool_calls": t.get("tool_calls"),
                       "error": t.get("error"), "deliverable_excerpt": (t.get("deliverable") or "")[:400]}
                      for t in out["tasks"]],
            "evidence": out["evidence"]}
        reg1 = ai_tools.build_project_registry(c, tenant, pid, slim=False)
        post = reg1.invoke("project.run_python_tests", {}, granted=["creation.test"], tenant_id=tenant,
                           context={"stage": "post-team"})["output"]
        ev["post_team_test"] = {k: post.get(k) for k in ("passed", "tests_run", "failures", "errors")}
        changed = sorted(k for k in after["files"] if after["files"].get(k) != before["files"].get(k))
        ev["changed_paths"] = changed
        workflow_after = after["files"].get("ci/migration_guard.yml", "")
        ev["guard_step_present_after"] = "python3 tools/check_migrations.py" in workflow_after
        ev["existing_step_preserved"] = "python3 -m unittest discover" in workflow_after
        calls = [call for t in out["tasks"] for call in (t.get("tool_calls") or [])]
        ev["tool_summary"] = {"total": len(calls),
                              "executed": sum(1 for x in calls if x.get("executed")),
                              "receipts_verified": sum(1 for x in calls if x.get("receipt_verified")),
                              "tools": sorted({x.get("tool") for x in calls if x.get("tool")})}
        ev["database"] = {"runs": c.execute("SELECT COUNT(*) FROM ai_team_runs WHERE tenant_id=?", (tenant,)).fetchone()[0],
                          "tasks_done": c.execute("SELECT COUNT(*) FROM ai_team_tasks WHERE tenant_id=? AND status='done'", (tenant,)).fetchone()[0],
                          "leases_completed": c.execute("SELECT COUNT(*) FROM team_agent_leases WHERE tenant_id=? AND status='completed'", (tenant,)).fetchone()[0],
                          "messages": c.execute("SELECT COUNT(*) FROM team_agent_messages WHERE tenant_id=?", (tenant,)).fetchone()[0]}
        restored = creation.restore_version(c, tenant, pid, before_version)
        rolled = creation.get_project(c, tenant, pid)
        ev["rollback"] = {"restored_from": before_version, "new_version": restored.get("version"),
                          "original_files_restored": all(rolled["files"].get(k) == v for k, v in before["files"].items())}
        ev["models_used"] = sorted({t.get("model") for t in out["tasks"] if t.get("model")} | {out["orchestrator"].get("model")})
        ev["provider"] = provider_mode
        required_roles = {"requirements_analyst", "backend_engineer", "test_engineer",
                          "independent_reviewer", "independent_verifier"}
        roles_done = {t["role"] for t in out["tasks"] if t["status"] == "done"}
        ev["qualified"] = bool(
            out["completed"] and not pre.get("passed") and post.get("passed") and post.get("tests_run", 0) > 0
            and changed == ["ci/migration_guard.yml"] and ev["guard_step_present_after"]
            and ev["existing_step_preserved"] and ev["tool_summary"]["executed"] >= 2
            and ev["tool_summary"]["receipts_verified"] >= 2 and ev["rollback"]["original_files_restored"]
            and required_roles <= roles_done)
    except Exception as exc:
        ev["error"] = type(exc).__name__ + ": " + str(exc)[:500]
    finally:
        try:
            td.cleanup()
        except Exception:
            pass
    _write_evidence(ev)
    print(json.dumps({"qualified": ev.get("qualified"), "error": ev.get("error"),
                      "changed_paths": ev.get("changed_paths"),
                      "baseline_test": ev.get("baseline_test"), "post_team_test": ev.get("post_team_test"),
                      "tools": ev.get("tool_summary"),
                      "tasks": [(t.get("role"), t.get("status"), t.get("model")) for t in ev.get("team", {}).get("tasks", [])]},
                     sort_keys=True))
    return 0 if ev.get("qualified") else 1


if __name__ == "__main__":
    raise SystemExit(main())
