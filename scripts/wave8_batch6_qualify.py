#!/usr/bin/env python3
"""Wave 8 batch 6 live qualification: reliable multi-model AI team, streaming, validated tool loop."""
import json, os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
os.environ.setdefault("POLSIA_LIVE_INFERENCE", "1")
from server import ai_runtime, ai_teams, ai_tools, creation, db, provider_manager as PM


def main():
    ev = {"schema": "ergynth.wave8.batch6.reliability/1", "credential_value_recorded": False, "spend_gbp": 0}
    if not os.environ.get("OPENCODE_GO_API_KEY"):
        print(json.dumps({"ok": False, "error": "OPENCODE_GO_API_KEY not present"})); return 2
    td = tempfile.TemporaryDirectory()
    try:
        d = db.Database(os.path.join(td.name, "q.db")); d.migrate(); c = d.connect()
        c.execute("INSERT INTO tenants (id, name) VALUES ('tn_q','Q')"); c.commit()
        PM.add_connection(c, "tn_q", name="Go", kind="opencode_go", model="gpt-5.6-luna", key_env="OPENCODE_GO_API_KEY")
        proj = creation.create_project(c, "tn_q", "Batch6 Ops", "Build a tenant isolated task tracking web application",
                                       kind="website", idempotency_key="b6-site")
        try:
            team = ai_teams.run_team(c, "tn_q",
                "Create a concise release readiness checklist covering security, backend API validation, tests and rollback for a tenant-isolated task app.",
                project_id=proj["project_id"], orchestrator_model="gpt-5.6-luna",
                specialist_models={"backend_engineer": ["glm-5.3-flash", "gpt-5.6-luna"],
                                   "test_engineer": ["deepseek-v4.1-flash-fast", "gpt-5.6-luna"],
                                   "documentation_agent": ["glm-5.3-flash", "gpt-5.6-luna"],
                                   "independent_verifier": "gpt-5.6-luna"},
                parallel=False, max_tasks=5)
            run = ai_teams.get_run(c, "tn_q", team["run_id"])
            ev["ai_team"] = {
                "ok": team["status"] == "completed" and run["status"] == "completed",
                "run_id": team["run_id"], "status": team["status"],
                "execution_mode": team["evidence"]["execution_mode"],
                "tasks": [{"role": t["role"], "status": t["status"], "provider": t["provider"], "model": t["model"]} for t in team["tasks"]],
                "tasks_detail": [{"role": x["role"], "status": x["status"], "model": x["model"],
                                   "duration_ms": x["duration_ms"],
                                   "attempts": (x.get("result", {}).get("_dispatch", {}) or {}).get("attempts", [])}
                                  for x in run["tasks_detail"]],
                "verification": team["verification"],
                "independence_claimed": team["evidence"]["independence_claimed"],
                "usage_total": team["evidence"]["usage_total"],
                "tasks_completed": team["evidence"]["tasks_completed"],
                "tasks_total": team["evidence"]["tasks_total"]}
        except Exception as exc:
            ev["ai_team"] = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)[:500]}
        try:
            events = list(ai_runtime.chat_stream(c, "tn_q", [{"role": "user", "content": "Reply with exactly: STREAM_OK"}],
                                                 max_tokens=64, timeout=60))
            deltas = [e.get("text", "") for e in events if e.get("type") == "delta"]
            final = events[-1] if events else {}
            ev["streaming"] = {"ok": bool(final.get("completed") and "".join(deltas).strip()),
                               "delta_count": len(deltas), "text": final.get("text", "")[:200],
                               "finish_reason": final.get("finish_reason"), "truncated": final.get("truncated"),
                               "usage": final.get("usage"), "type": final.get("type")}
        except Exception as exc:
            ev["streaming"] = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)[:300]}
        try:
            tools_out = ai_tools.run_tool_loop(c, "tn_q", proj["project_id"],
                "Inspect project files, read the development graph summary, run project tests, then give a one-sentence status report.",
                model="gpt-5.6-luna", granted=["creation.read", "creation.test"], max_steps=5)
            ev["tool_calling"] = {"ok": bool(tools_out["completed"] and any(x.get("executed") for x in tools_out["tool_calls"])),
                                  "completed": tools_out["completed"], "answer": tools_out.get("answer", "")[:300],
                                  "tool_calls": [{"tool": x.get("tool"), "executed": x.get("executed"), "error": x.get("error")} for x in tools_out["tool_calls"]],
                                  "mode": tools_out["mode"], "native_tool_calling": False}
        except Exception as exc:
            ev["tool_calling"] = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)[:300]}
        ev["ok"] = bool(ev.get("ai_team", {}).get("ok") and ev.get("streaming", {}).get("ok") and ev.get("tool_calling", {}).get("ok"))
    except Exception as exc:
        ev["error"] = type(exc).__name__ + ": " + str(exc)[:500]; ev["ok"] = False
    finally:
        td.cleanup()
    if "--write-evidence" in sys.argv:
        os.makedirs(os.path.join(ROOT, "docs", "evidence"), exist_ok=True)
        with open(os.path.join(ROOT, "docs", "evidence", "wave8-batch6-reliability.json"), "w") as fh:
            json.dump(ev, fh, indent=2); fh.write("\n")
    print(json.dumps(ev, indent=2))
    return 0 if ev.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
