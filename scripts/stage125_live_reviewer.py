#!/usr/bin/env python3
"""Stage 125: genuine live reviewer qualification using authorised providers."""
import hashlib, json, os, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("POLSIA_LIVE_INFERENCE", "1")
from server import ai_collaboration as ac, collaboration_controller as ctrl, db, hive_intelligence as HI, live_reviewer as LR


def sha_file(p):
    return "sha256:" + hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ev = {"schema": "ergynth.stage125.live-reviewer/1", "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
          "spend_gbp": 0, "credential_value_recorded": False, "status": "NOT_RUN", "live_provider_call": False}
    td = tempfile.TemporaryDirectory(); path = os.path.join(td.name, "live.db")
    d = db.Database(path); d.migrate(); conn = d.connect()
    tenant = "tn_stage125"
    conn.execute("INSERT INTO tenants (id,name) VALUES (?,?)", (tenant, "Stage125")); conn.commit()
    ac.register_protocol(conn, "Improved Development Loop", "1.0", ac.STAGES)
    cycle = ac.create_cycle(conn, tenant, "Live independent review of collaboration module candidate",
                            reviewer_id="kai:live-reviewer", executor_id="pi:executor", budget_minor=0,
                            idempotency_key="stage125-live-reviewer")
    specs = []
    if os.environ.get("OPENCODE_GO_API_KEY"):
        specs.append({"kind": "opencode_go", "model": "gpt-5.6-luna", "key_env": "OPENCODE_GO_API_KEY"})
    if os.environ.get("OPENROUTER_API_KEY"):
        specs.append({"kind": "openrouter", "model": "deepseek/deepseek-chat-v3-0324:free", "key_env": "OPENROUTER_API_KEY"})
    ev["provider_specs"] = [{"kind": s["kind"], "model": s["model"], "key_ref": "env:" + s["key_env"]} for s in specs]
    if not specs:
        ev["status"] = "BLOCKED_CREDENTIAL"; ev["error"] = "no authorised provider credential in environment"
        outpath = ROOT / "docs" / "evidence" / "stage125-live-reviewer.json"; outpath.parent.mkdir(parents=True, exist_ok=True)
        outpath.write_text(json.dumps(ev, indent=1, sort_keys=True)); print(json.dumps({"status": ev["status"]})); return 2
    try:
        chain = HI.ProviderChain.from_specs(specs)
        # Real immutable candidate evidence from repository files (no secrets).
        candidate = ROOT / "server" / "ai_collaboration.py"
        testfile = ROOT / "server" / "tests" / "test_stage120_ai_collaboration.py"
        evidence_path = ROOT / "docs" / "evidence" / "stage120-ai-collaboration.json"
        evidence = json.loads(evidence_path.read_text()) if evidence_path.exists() else {}
        request = {
            "cycle_id": cycle["id"], "task_id": "stage125-candidate-review",
            "candidate_revision": "working-tree-candidate",
            "source_digest": sha_file(candidate),
            "requirements": ["Persistent multi-AI collaboration message bus", "Reviewer instruction validation", "Tenant isolation", "Budget enforcement", "Checkpoint recovery"],
            "acceptance_criteria": ["Collaboration tests pass", "Untrusted instructions rejected", "No credential disclosure"],
            "test_evidence": {"test_file_digest": sha_file(testfile), "recorded_evidence": {k: evidence.get(k) for k in ("status", "tests", "capabilities") if k in evidence}},
            "evidence_refs": ["docs/evidence/stage120-ai-collaboration.json", "server/ai_collaboration.py", "server/tests/test_stage120_ai_collaboration.py"],
        }
        reviewer = LR.LiveReviewer(chain, reviewer_id="kai:live-reviewer", max_retries=2, timeout=90.0)
        ev["status"] = "CALLING_PROVIDER"
        result = reviewer.review(conn, tenant, **request)
        ev["provider"] = result.get("provider"); ev["model"] = result.get("model")
        ev["usage"] = result.get("usage"); ev["attempts"] = result.get("attempts")
        ev["fallback_attempts"] = result.get("fallback_attempts")
        ev["genuine_inference"] = bool(result.get("genuine_inference"))
        ev["live_provider_call"] = bool(result.get("provider"))
        rev = result["review"]
        ev["review_outcome"] = rev.get("outcome"); ev["findings"] = rev.get("findings")
        ev["severity"] = rev.get("severity"); ev["validation"] = "validated" if rev.get("content") is not None else "blocked_or_invalid"
        ev["source_digest"] = request["source_digest"]
        if rev.get("content") is not None:
            applied = LR.apply_review(conn, tenant, cycle["id"], result)
            ev["controller_record"] = applied
            ev["cycle_status_after"] = ac.get_cycle(conn, tenant, cycle["id"])["status"]
            ev["status"] = "LIVE_REVIEW_VALIDATED_AND_RECORDED"
        else:
            ev["status"] = "LIVE_PROVIDER_UNAVAILABLE_OR_INVALID"
            ev["error"] = result.get("attempts")
        ev["qualified"] = bool(ev["genuine_inference"] and ev["live_provider_call"] and ev["cycle_status_after" if "cycle_status_after" in ev else "status"] in ("executing", "completed", "paused"))
    except Exception as exc:
        ev["error"] = type(exc).__name__ + ": " + str(exc)[:500]
        ev["status"] = "ERROR"
    finally:
        try: conn.close(); td.cleanup()
        except Exception: pass
    outpath = ROOT / "docs" / "evidence" / "stage125-live-reviewer.json"
    outpath.parent.mkdir(parents=True, exist_ok=True)
    outpath.write_text(json.dumps(ev, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: ev.get(k) for k in ("status", "qualified", "provider", "model", "genuine_inference", "review_outcome", "cycle_status_after", "error")}, sort_keys=True))
    return 0 if ev.get("qualified") else 1


if __name__ == "__main__":
    raise SystemExit(main())
