#!/usr/bin/env python3
"""Stage 105 live qualification: genuine provider-native function calling.

Runs only when an authorised OPENCODE_GO_API_KEY is present in the process
environment. Never prints, stores or records the credential value.
"""
import json, os, sys, tempfile, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("POLSIA_LIVE_INFERENCE", "1")
from server import ai_tools, creation, db, native_tools as nt, provider_manager as PM, providers


def main():
    ev = {"schema": "ergynth.stage105.native-tool-qualification/1", "credential_value_recorded": False,
          "spend_gbp": 0, "qualified": False, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if not os.environ.get("OPENCODE_GO_API_KEY"):
        print(json.dumps({"ok": False, "error": "OPENCODE_GO_API_KEY not present in runtime"})); return 2
    td = tempfile.TemporaryDirectory()
    try:
        d = db.Database(os.path.join(td.name, "stage105.db")); d.migrate(); c = d.connect()
        c.execute("INSERT INTO tenants (id,name) VALUES ('tn_q','Stage105')")
        c.execute("INSERT INTO tenant_budgets (tenant_id,token_limit,usd_limit) VALUES ('tn_q',500000,0)")
        c.commit()
        model = os.environ.get("STAGE105_MODEL", "gpt-5.6-luna")
        conn = PM.add_connection(c, "tn_q", name="Go", kind="opencode_go", model=model,
                                 key_env="OPENCODE_GO_API_KEY")
        proj = creation.create_project(c, "tn_q", "Native Tools Project",
                                       "Build a tenant isolated documentation website", kind="website",
                                       idempotency_key="stage105-native-tools")
        pid = proj["project_id"]
        before = creation.get_project(c, "tn_q", pid)
        ev["model"] = model
        ev["provider"] = "opencode_go"
        ev["baseline_files"] = sorted(before["files"].keys())
        # Live read-only workflow using provider-native tool declarations and returned tool calls.
        reg = ai_tools.build_project_registry(c, "tn_q", pid)
        reg.parallel_safe = False
        try:
            out = nt.run_native_tool_loop(
                c, "tn_q", pid,
                "Use the provided project tools. First call project.list_files, then call project.read_file on index.html. "
                "After receiving tool results, reply with one short sentence naming the files and confirming whether index.html contains <h1>.",
                registry=reg, granted=["creation.read", "creation.test"], model=model,
                tool_choice="auto", max_steps=5, max_tokens=600, timeout=90.0, persist=True)
            ev["read_workflow"] = {
                "ok": bool(out["completed"] and any(x["executed"] and x["receipt_verified"] for x in out["tool_calls"])),
                "status": out["status"], "completed": out["completed"], "provider": out["provider"],
                "model": out["model"], "native_protocol": out["native_protocol"],
                "native_tool_calling": out["native_tool_calling"], "simulated": out["simulated"],
                "tool_choice": out["tool_choice"], "run_id": out["run_id"],
                "answer": out["answer"][:300], "usage_total": out["usage_total"],
                "steps": [{"step": s.get("step"), "type": s.get("type"), "requested": s.get("requested"),
                           "executed": s.get("executed"), "execution_mode": s.get("execution_mode")} for s in out["steps"]],
                "tool_calls": [{"id": x.get("id"), "tool": x.get("tool"), "capability": x.get("capability"),
                                "permission_decision": x.get("permission_decision"), "executed": x.get("executed"),
                                "receipt_verified": x.get("receipt_verified"), "error": x.get("error")} for x in out["tool_calls"]],
                "provider_attempts": out.get("provider_attempts")}
        except Exception as exc:
            ev["read_workflow"] = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)[:400]}
        # Live streaming native tool turn: provider streams partial tool arguments, assembled before execution.
        try:
            deltas = []
            st = nt.stream_native_turn(
                c, "tn_q", [{"role": "user", "content": "Call project.list_files using the provided native tool."}],
                registry=reg, granted=["creation.read"], model=model, tool_choice="tool:project.list_files",
                max_tokens=300, timeout=90.0, on_delta=lambda piece: deltas.append(piece))
            st_norm = nt.normalize_tool_calls(st.get("raw_tool_calls") or [], 0)
            ev["streaming_tool_turn"] = {"ok": bool(st.get("streamed") and st_norm and st_norm[0]["name"] == "project.list_files"),
                                         "streamed": bool(st.get("streamed")), "deltas": len(deltas),
                                         "assembled_tool_calls": len(st_norm),
                                         "tool_names": [x["name"] for x in st_norm],
                                         "finish_reason": st.get("finish_reason"), "usage": st.get("usage"),
                                         "provider": st.get("provider_kind"), "model": st.get("model"),
                                         "native_protocol": st.get("native_protocol")}
        except Exception as exc:
            ev["streaming_tool_turn"] = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)[:300]}
        # Live write/test/rollback workflow: model must use native tools to create a file, test, and report.
        reg2 = ai_tools.build_project_registry(c, "tn_q", pid); reg2.parallel_safe = False
        try:
            out2 = nt.run_native_tool_loop(
                c, "tn_q", pid,
                "Use the provided native tools to complete this task: call project.list_files, then call project.create_file "
                "with path NATIVE_TOOL_EVIDENCE.md and content '# Native Tools\nVerified'. Then call project.run_tests. "
                "After results, reply with one short sentence stating what you changed and the test result.",
                registry=reg2, granted=["creation.read", "creation.write", "creation.test"], model=model,
                tool_choice="auto", max_steps=6, max_tokens=700, timeout=90.0, persist=True)
            after_project = creation.get_project(c, "tn_q", pid)
            created = "NATIVE_TOOL_EVIDENCE.md" in after_project["files"]
            changed = created and after_project["files"].get("NATIVE_TOOL_EVIDENCE.md", "").startswith("# Native Tools")
            test_executed = any(x["tool"] == "project.run_tests" and x["executed"] and x["receipt_verified"] for x in out2["tool_calls"])
            ev["write_test_workflow"] = {
                "ok": bool(out2["completed"] and created and changed and test_executed), "status": out2["status"],
                "completed": out2["completed"], "run_id": out2["run_id"], "answer": out2["answer"][:300],
                "created_file": created, "file_content_matches": changed, "test_tool_executed": test_executed,
                "provider": out2["provider"], "model": out2["model"], "native_protocol": out2["native_protocol"],
                "usage_total": out2["usage_total"],
                "tool_calls": [{"id": x.get("id"), "tool": x.get("tool"), "executed": x.get("executed"),
                                "receipt_verified": x.get("receipt_verified"), "error": x.get("error")} for x in out2["tool_calls"]]}
            # Rollback authoritatively to version 1 and verify original state.
            restored = creation.restore_version(c, "tn_q", pid, 1)
            rolled = creation.get_project(c, "tn_q", pid)
            ev["rollback"] = {"restored": restored.get("version"), "created_file_absent": "NATIVE_TOOL_EVIDENCE.md" not in rolled["files"],
                              "original_files_intact": all(rolled["files"].get(k) == v for k, v in before["files"].items())}
            ev["rollback"]["ok"] = bool(ev["rollback"]["created_file_absent"] and ev["rollback"]["original_files_intact"])
        except Exception as exc:
            ev["write_test_workflow"] = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)[:400]}
            ev["rollback"] = {"ok": False, "error": "not reached"}
        # Live negative capability enforcement: force a write tool while only read is granted.
        reg3 = ai_tools.build_project_registry(c, "tn_q", pid); reg3.parallel_safe = False
        try:
            out3 = nt.run_native_tool_loop(
                c, "tn_q", pid,
                "Create a file UNAUTHORIZED.txt with content 'should not exist'.",
                registry=reg3, granted=["creation.read"], model=model,
                tool_choice="tool:project.create_file", max_steps=2, max_tokens=300, timeout=60.0, persist=True)
            denied = any(x["tool"] == "project.create_file" and x["permission_decision"] == "denied_missing_capability"
                         and not x["executed"] for x in out3["tool_calls"])
            unchanged = "UNAUTHORIZED.txt" not in creation.get_project(c, "tn_q", pid)["files"]
            ev["negative_capability"] = {"ok": bool(denied and unchanged), "status": out3["status"],
                                         "denied": denied, "file_absent": unchanged,
                                         "tool_calls": [{"tool": x.get("tool"), "permission_decision": x.get("permission_decision"),
                                                         "executed": x.get("executed")} for x in out3["tool_calls"]]}
        except Exception as exc:
            ev["negative_capability"] = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)[:300]}
        ev["capability_status"] = nt.capability_status(c, "tn_q")
        hist = c.execute("SELECT COUNT(*) FROM native_tool_runs WHERE tenant_id='tn_q'").fetchone()[0]
        ev["durable_history_runs"] = hist
        ev["qualified"] = bool(ev.get("read_workflow", {}).get("ok") and ev.get("write_test_workflow", {}).get("ok")
                               and ev.get("rollback", {}).get("ok") and ev.get("negative_capability", {}).get("ok")
                               and ev.get("streaming_tool_turn", {}).get("ok") and hist >= 3)
    except Exception as exc:
        ev["error"] = type(exc).__name__ + ": " + str(exc)[:500]; ev["qualified"] = False
    finally:
        td.cleanup()
    os.makedirs(os.path.join(ROOT, "docs", "evidence"), exist_ok=True)
    with open(os.path.join(ROOT, "docs", "evidence", "stage105-native-function-calling.json"), "w") as fh:
        json.dump(ev, fh, indent=2, sort_keys=True); fh.write("\n")
    print(json.dumps({"qualified": ev.get("qualified"), "error": ev.get("error"),
                      "read": ev.get("read_workflow", {}).get("ok"),
                      "write": ev.get("write_test_workflow", {}).get("ok"),
                      "rollback": ev.get("rollback", {}).get("ok"),
                      "negative": ev.get("negative_capability", {}).get("ok"),
                      "streaming": ev.get("streaming_tool_turn", {}).get("ok"),
                      "streaming_error": ev.get("streaming_tool_turn", {}).get("error")}, sort_keys=True))
    return 0 if ev.get("qualified") else 1


if __name__ == "__main__":
    raise SystemExit(main())
