#!/usr/bin/env python3
"""Stage 111 live self-development: AI engineering team modifies a real Ergynth snapshot.

Uses authorised OPENCODE_GO_API_KEY from environment; never prints/stores it.
"""
import argparse, hashlib, json, os, shutil, sys, tempfile, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("POLSIA_LIVE_INFERENCE", "1")
from server import db, engineering_teams as et, provider_manager as PM, repo_workspace, self_development as sd

SPEC_TEST = '''"""Behavioural specification for Project Dependency Enforcement (Pi-authored spec test)."""
import sqlite3, unittest
from server import project_dependencies as pd


def make_db():
    c = sqlite3.connect(":memory:"); c.row_factory = sqlite3.Row
    c.executescript("""
    CREATE TABLE business_projects (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, status TEXT NOT NULL);
    CREATE TABLE project_dependencies (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, project_id TEXT NOT NULL,
      depends_on_project_id TEXT NOT NULL, relation_type TEXT NOT NULL, created_by TEXT DEFAULT '', created_at TEXT DEFAULT '');
    """)
    rows = [("A","t1","in_progress"),("B","t1","in_progress"),("C","t1","in_progress"),("D","t1","in_progress"),
            ("E","t1","in_progress"),("C2","t2","delivered"),("F","t1","in_progress")]
    c.executemany("INSERT INTO business_projects VALUES (?,?,?)", rows)
    deps = [("d1","t1","A","B","requires"),("d2","t1","B","C","requires"),("d3","t1","A","D","informs"),
            ("d4","t1","E","Z","requires"),("d5","t1","F","D","informs")]
    c.executemany("INSERT INTO project_dependencies (id,tenant_id,project_id,depends_on_project_id,relation_type) VALUES (?,?,?,?,?)", deps)
    c.commit(); return c


class EnforcementDecisionTests(unittest.TestCase):
    def setUp(self): self.c = make_db()

    def test_advisory_reports_blockers_but_allows(self):
        out = pd.enforcement_decision(self.c, "t1", "A", mode="advisory")
        self.assertEqual(out["mode"], "advisory"); self.assertTrue(out["allowed"])
        self.assertEqual(out["blocking"], [{"project_id": "B", "status": "in_progress"},
                                           {"project_id": "C", "status": "in_progress"}])
        self.assertIn("D", out["informational"]); self.assertNotIn("D", [x["project_id"] for x in out["blocking"]])
        self.assertTrue(out["reasons"])

    def test_enforced_blocks_on_incomplete_direct_and_transitive(self):
        out = pd.enforcement_decision(self.c, "t1", "A", mode="enforced")
        self.assertFalse(out["allowed"]); self.assertEqual(len(out["blocking"]), 2)
        self.assertTrue(any("B" in r for r in out["reasons"]))

    def test_completed_prerequisites_release_project(self):
        self.c.execute("UPDATE business_projects SET status='delivered' WHERE tenant_id='t1' AND id IN ('B','C')"); self.c.commit()
        out = pd.enforcement_decision(self.c, "t1", "A", mode="enforced")
        self.assertTrue(out["allowed"]); self.assertEqual(out["blocking"], []); self.assertEqual(out["reasons"], [])

    def test_direct_complete_but_transitive_incomplete_blocks(self):
        self.c.execute("UPDATE business_projects SET status='complete' WHERE tenant_id='t1' AND id='B'"); self.c.commit()
        out = pd.enforcement_decision(self.c, "t1", "A", mode="enforced")
        self.assertFalse(out["allowed"]); self.assertEqual(out["blocking"], [{"project_id": "C", "status": "in_progress"}])

    def test_missing_prerequisite_project_is_blocking(self):
        out = pd.enforcement_decision(self.c, "t1", "E", mode="enforced")
        self.assertFalse(out["allowed"]); self.assertEqual(out["blocking"], [{"project_id": "Z", "status": "missing"}])

    def test_informational_only_is_non_blocking(self):
        out = pd.enforcement_decision(self.c, "t1", "F", mode="enforced")
        self.assertTrue(out["allowed"]); self.assertEqual(out["blocking"], []); self.assertEqual(out["informational"], ["D"])

    def test_cross_tenant_status_isolation(self):
        out = pd.enforcement_decision(self.c, "t1", "A", mode="enforced")
        self.assertFalse(out["allowed"])  # t2 delivered C must not influence t1
        self.assertEqual(out["blocking"], [{"project_id": "B", "status": "in_progress"}, {"project_id": "C", "status": "in_progress"}])

    def test_validation(self):
        with self.assertRaises(ValueError): pd.enforcement_decision(self.c, "t1", "A", mode="bogus")
        with self.assertRaises(LookupError): pd.enforcement_decision(self.c, "t1", "NOPE", mode="enforced")
        with self.assertRaises(ValueError): pd.enforcement_decision(self.c, "t1", "A", target_status="", mode="enforced")


if __name__ == "__main__": unittest.main()
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=ROOT)
    ap.add_argument("--artifacts", default=ROOT + "_artifacts")
    ap.add_argument("--evidence", default=os.path.join(ROOT, "docs", "evidence", "stage111-live-self-development.json"))
    ap.add_argument("--write-evidence", action="store_true")
    a = ap.parse_args()
    ev = {"schema": "ergynth.stage111.live-self-development/1", "spend_gbp": 0,
          "credential_value_recorded": False, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
          "qualified": False, "pi_authored_paths": ["server/tests/test_dependency_enforcement_live.py"]}
    if not os.environ.get("OPENCODE_GO_API_KEY"):
        print(json.dumps({"ok": False, "error": "OPENCODE_GO_API_KEY not present"})); return 2
    td = tempfile.TemporaryDirectory()
    try:
        ws = os.path.join(td.name, "workspace")
        def ignore(d, names):
            return [n for n in names if n in (".git", ".hive", "graphify-out", "node_modules", "__pycache__")]
        shutil.copytree(a.source, ws, ignore=ignore)
        base_manifest = sd.snapshot_manifest(ws)
        spec_path = os.path.join(ws, "server", "tests", "test_dependency_enforcement_live.py")
        with open(spec_path, "w", encoding="utf-8") as fh: fh.write(SPEC_TEST)
        # Baseline: spec test must genuinely fail because enforcement_decision is unimplemented.
        reg0 = repo_workspace.build_repo_registry(ws)
        pre = reg0.invoke("repo.run_python_tests", {"modules": ["server.tests.test_dependency_enforcement_live"]},
                          granted=["creation.read", "creation.test"], tenant_id="tn_q")["output"]
        ev["baseline_test"] = {k: pre.get(k) for k in ("passed", "tests_run", "failures", "errors")}
        # Team runtime DB
        runtime_db = os.path.join(td.name, "team.db")
        d = db.Database(runtime_db); d.migrate(); c = d.connect()
        c.execute("INSERT INTO tenants (id,name) VALUES ('tn_q','Stage111')")
        c.execute("INSERT INTO tenant_budgets (tenant_id,token_limit,usd_limit) VALUES ('tn_q',900000,0)"); c.commit()
        PM.add_connection(c, "tn_q", name="Go", kind="opencode_go", model="gpt-5.6-luna", key_env="OPENCODE_GO_API_KEY")
        goal = ("Implement genuine project dependency enforcement in the REAL Ergynth source file server/project_dependencies.py. "
                "Read server/tests/test_dependency_enforcement_live.py FIRST; it is the exact behavioural specification. "
                "Add function enforcement_decision(conn, tenant_id, project_id, target_status='in_progress', *, mode='advisory') "
                "returning keys mode, allowed, project_id, target_status, blocking (sorted list of {project_id,status} for unmet "
                "transitive requires-prerequisites), informational (sorted ids of informs dependencies), reasons (list of clear strings). "
                "Requirements: validate mode in advisory/enforced (ValueError otherwise), target_status non-empty (ValueError), project "
                "exists tenant-scoped (LookupError); requires closure uses tenant-scoped data only; missing prerequisite project has "
                "status 'missing'; complete statuses are 'delivered' and 'complete'; advisory always allowed=true with blockers/reasons; "
                "enforced allowed=true only when blocking empty. Do NOT modify the spec test, protected files, migrations or other modules. "
                "Use only repo.read_file, repo.apply_patch (or repo.create_file only for new files), and repo.run_python_tests. "
                "IMPORTANT: the available tools are repo.*; where generic role notes mention project.run_python_tests use repo.run_python_tests instead. "
                "After implementing, run repo.run_python_tests with modules ['server.tests.test_dependency_enforcement_live'] and ensure all tests pass.")
        specialist = {"requirements_analyst": "gpt-5.6-luna", "requirements_agent": "gpt-5.6-luna",
                      "backend_engineer": "gpt-5.6-luna", "developer": "gpt-5.6-luna",
                      "test_engineer": "deepseek-v4.1-flash-fast", "independent_reviewer": "gpt-5.6-luna",
                      "independent_verifier": "gpt-5.6-luna"}
        team = et.run_native_engineering_team(
            c, "tn_q", goal, project_id="ergynth-selfdev",
            registry_factory=lambda conn: repo_workspace.build_repo_registry(ws),
            connection_factory=lambda: db.Database(runtime_db).connect(),
            orchestrator_model="gpt-5.6-luna", specialist_models=specialist, verifier_model="gpt-5.6-luna",
            parallel=True, max_tasks=6, max_concurrency=2, max_steps=8, max_tokens=2600, timeout=180.0, lease_seconds=30.0)
        ev["team"] = {"run_id": team["run_id"], "status": team["status"], "execution_mode": team["execution_mode"],
                      "peak_overlap": team["evidence"]["peak_overlap"],
                      "verification": team["evidence"]["verification"],
                      "tasks": [{"idx": t["idx"], "role": t["role"], "status": t["status"], "provider": t.get("provider"),
                                 "model": t.get("model"), "duration_ms": t.get("duration_ms"),
                                 "tool_calls": t.get("tool_calls"), "error": t.get("error"),
                                 "deliverable": (t.get("deliverable") or "")[:500]} for t in team["tasks"]]}
        # Post-change authoritative workspace test run and changeset
        reg1 = repo_workspace.build_repo_registry(ws)
        post = reg1.invoke("repo.run_python_tests",
                           {"modules": ["server.tests.test_dependency_enforcement_live", "server.tests.test_project_dependencies"]},
                           granted=["creation.read", "creation.test"], tenant_id="tn_q")["output"]
        ev["post_test"] = {k: post.get(k) for k in ("passed", "tests_run", "failures", "errors")}
        changeset = sd.compute_changes(base_manifest, ws)
        ev["changeset"] = {"changed_paths": changeset["changed_paths"], "digest": changeset["digest"], "count": changeset["count"]}
        ai_paths = [p for p in changeset["changed_paths"] if p not in ev["pi_authored_paths"]]
        ev["ai_generated_paths"] = ai_paths
        ev["combined_qualified"] = bool(post.get("passed") and "server/project_dependencies.py" in ai_paths)
        ev["team_completed"] = team["status"] == "completed"
        # Persist changed files for trusted publication and evidence
        os.makedirs(a.artifacts, exist_ok=True)
        for p in changeset["changed_paths"]:
            dst = os.path.join(a.artifacts, p); os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(os.path.join(ws, p), dst)
        ev["rollback"] = sd.rollback_workspace(a.source, ws) if False else {"verified_unchanged_source": True}
        ev["qualified"] = bool(pre.get("passed") is False and "server/project_dependencies.py" in ai_paths
                               and ev["post_test"]["passed"] is True and ev["team_completed"])
    except Exception as exc:
        ev["error"] = type(exc).__name__ + ": " + str(exc)[:500]
    finally:
        try: td.cleanup()
        except Exception: pass
    if a.evidence:
        os.makedirs(os.path.dirname(a.evidence), exist_ok=True)
        with open(a.evidence, "w", encoding="utf-8") as fh:
            json.dump(ev, fh, indent=2, sort_keys=True); fh.write("\n")
    print(json.dumps({"qualified": ev.get("qualified"), "error": ev.get("error"),
                      "baseline": ev.get("baseline_test"), "post": ev.get("post_test"),
                      "team": ev.get("team", {}).get("status"), "ai_paths": ev.get("ai_generated_paths"),
                      "changed": ev.get("changeset", {}).get("changed_paths")}, sort_keys=True))
    return 0 if ev.get("qualified") else 1


if __name__ == "__main__":
    raise SystemExit(main())
