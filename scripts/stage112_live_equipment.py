#!/usr/bin/env python3
"""Stage 112 live self-development: AI team implements equipment allocation in real Ergynth snapshot."""
import argparse, json, os, shutil, sys, tempfile, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("POLSIA_LIVE_INFERENCE", "1")
from server import db, engineering_teams as et, provider_manager as PM, repo_workspace, self_development as sd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=ROOT)
    ap.add_argument("--artifacts", default=ROOT + "_artifacts")
    ap.add_argument("--evidence", default=os.path.join(ROOT, "docs", "evidence", "stage112-live-equipment.json"))
    a = ap.parse_args()
    ev = {"schema": "ergynth.stage112.live-equipment-allocation/1", "spend_gbp": 0,
          "credential_value_recorded": False, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
          "qualified": False, "pi_authored_paths": ["server/tests/test_equipment_allocation_live.py",
          "server/migrations/035_equipment_allocation.sql", "scripts/stage112_live_equipment.py"]}
    if not os.environ.get("OPENCODE_GO_API_KEY"):
        print(json.dumps({"ok": False, "error": "OPENCODE_GO_API_KEY not present"})); return 2
    td = tempfile.TemporaryDirectory()
    try:
        ws = os.path.join(td.name, "workspace")
        shutil.copytree(a.source, ws, ignore=lambda d, names: [n for n in names if n in (".git", ".hive", "graphify-out", "node_modules", "__pycache__")])
        base_manifest = sd.snapshot_manifest(ws)
        reg0 = repo_workspace.build_repo_registry(ws)
        pre = reg0.invoke("repo.run_python_tests", {"modules": ["server.tests.test_equipment_allocation_live"]},
                          granted=["creation.read", "creation.test"], tenant_id="tn_q")["output"]
        ev["baseline_test"] = {k: pre.get(k) for k in ("passed", "tests_run", "failures", "errors")}
        runtime_db = os.path.join(td.name, "team.db")
        d = db.Database(runtime_db); d.migrate(); c = d.connect()
        c.execute("INSERT INTO tenants (id,name) VALUES ('tn_q','Stage112')")
        c.execute("INSERT INTO tenant_budgets (tenant_id,token_limit,usd_limit) VALUES ('tn_q',900000,0)"); c.commit()
        PM.add_connection(c, "tn_q", name="Go", kind="opencode_go", model="gpt-5.6-luna", key_env="OPENCODE_GO_API_KEY")
        goal = ("Implement genuine equipment allocation and reservations in a NEW module server/equipment_allocation.py. "
                "Read server/tests/test_equipment_allocation_live.py FIRST; it is the exact behavioural specification and must not be modified. "
                "Also read server/migrations/035_equipment_allocation.sql for table schemas. "
                "Implement all functions used by the spec: set_equipment_status, reserve_equipment, cancel_reservation, release_reservation, "
                "availability, list_reservations, expire_reservations, history. Use parameterized SQL, tenant-scoped queries, "
                "BEGIN IMMEDIATE atomic reservations and busy timeout for concurrency, idempotency_key unique handling, structured "
                "reserved/reason/conflicts results as asserted by the spec, and append audit events. Do NOT modify the spec, migrations, "
                "protected files or existing modules. Use repo.read_file, repo.create_file, repo.run_python_tests. "
                "Available tools are repo.*; where role notes say project.run_python_tests use repo.run_python_tests. "
                "After creating the module run repo.run_python_tests with modules ['server.tests.test_equipment_allocation_live'] and ensure all 8 tests pass.")
        specialist = {"requirements_analyst": "gpt-5.6-luna", "requirements_agent": "gpt-5.6-luna",
                      "backend_engineer": "gpt-5.6-luna", "developer": "gpt-5.6-luna",
                      "test_engineer": "deepseek-v4.1-flash-fast", "independent_reviewer": "gpt-5.6-luna",
                      "independent_verifier": "gpt-5.6-luna"}
        team = et.run_native_engineering_team(
            c, "tn_q", goal, project_id="ergynth-equipment-allocation",
            registry_factory=lambda conn: repo_workspace.build_repo_registry(ws),
            connection_factory=lambda: db.Database(runtime_db).connect(),
            orchestrator_model="gpt-5.6-luna", specialist_models=specialist, verifier_model="gpt-5.6-luna",
            parallel=True, max_tasks=6, max_concurrency=2, max_steps=8, max_tokens=6500, timeout=240.0, lease_seconds=30.0)
        ev["team"] = {"run_id": team["run_id"], "status": team["status"], "execution_mode": team["execution_mode"],
                      "peak_overlap": team["evidence"]["peak_overlap"], "verification": team["evidence"]["verification"],
                      "tasks": [{"idx": t["idx"], "role": t["role"], "status": t["status"], "provider": t.get("provider"),
                                 "model": t.get("model"), "duration_ms": t.get("duration_ms"),
                                 "tool_calls": t.get("tool_calls"), "error": t.get("error"),
                                 "deliverable": (t.get("deliverable") or "")[:500]} for t in team["tasks"]]}
        reg1 = repo_workspace.build_repo_registry(ws)
        post = reg1.invoke("repo.run_python_tests", {"modules": ["server.tests.test_equipment_allocation_live"]},
                           granted=["creation.read", "creation.test"], tenant_id="tn_q")["output"]
        ev["post_test"] = {k: post.get(k) for k in ("passed", "tests_run", "failures", "errors")}
        ch = sd.compute_changes(base_manifest, ws)
        ev["changeset"] = {"changed_paths": ch["changed_paths"], "digest": ch["digest"], "count": ch["count"]}
        ev["ai_generated_paths"] = [p for p in ch["changed_paths"] if p not in ev["pi_authored_paths"]]
        ev["qualified"] = bool(team["status"] == "completed" and "server/equipment_allocation.py" in ev["ai_generated_paths"]
                               and post.get("passed") is True and post.get("tests_run") == 8)
        os.makedirs(a.artifacts, exist_ok=True)
        for p in ch["changed_paths"]:
            dst = os.path.join(a.artifacts, p); os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(os.path.join(ws, p), dst)
        ev["artifacts"] = ch["changed_paths"]
    except Exception as exc:
        ev["error"] = type(exc).__name__ + ": " + str(exc)[:600]
    finally:
        try: td.cleanup()
        except Exception: pass
    os.makedirs(os.path.dirname(a.evidence), exist_ok=True)
    with open(a.evidence, "w", encoding="utf-8") as fh: json.dump(ev, fh, indent=2, sort_keys=True)
    print(json.dumps({"qualified": ev.get("qualified"), "error": ev.get("error"), "baseline": ev.get("baseline_test"),
                      "post": ev.get("post_test"), "team": ev.get("team", {}).get("status"),
                      "ai_paths": ev.get("ai_generated_paths")}, sort_keys=True))
    return 0 if ev.get("qualified") else 1


if __name__ == "__main__":
    raise SystemExit(main())
