#!/usr/bin/env python3
"""Stage 129: genuine worker -> evidence -> automatic live review -> corrective loop."""
import argparse, hashlib, json, os, sys, tempfile, time, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("POLSIA_LIVE_INFERENCE", "1")
from server import ai_collaboration as ac, collaboration_controller as ctrl, collaboration_worker as cw, db, hive_intelligence as HI, live_reviewer as LR, ai_tools


def sha_file(p):
    return "sha256:" + hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--mode", choices=("demonstration", "qualification"), default="demonstration")
    args = ap.parse_args()
    ev = {"schema": "ergynth.stage129.live-collaboration/1", "mode": args.mode, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
          "spend_gbp": 0, "credential_value_recorded": False, "status": "NOT_RUN", "iterations": [],
          "manual_interventions": []}
    td = tempfile.TemporaryDirectory(); path = os.path.join(td.name, "live_collab.db")
    d = db.Database(path); d.migrate(); conn = d.connect()
    tenant = "tn_stage129"
    conn.execute("INSERT INTO tenants (id,name) VALUES (?,?)", (tenant, "Stage129")); conn.commit()
    ac.register_protocol(conn, "Improved Development Loop", "1.0", ac.STAGES)
    cycle = ac.create_cycle(conn, tenant, "Execute bounded verification tests and produce persistent evidence for independent live review",
                            reviewer_id="kai:live-reviewer", executor_id="pi:worker-loop", budget_minor=100,
                            idempotency_key="stage129-cycle")
    ctrl.start(conn, tenant, cycle["id"])
    ac._create_work_item(conn, tenant, cycle["id"], "", {"capability": "engineering",
        "instruction": "Run bounded Stage 127/128 verification tests against actual source and persist evidence artifact",
        "requirement_ids": ["R-1"]})
    def handler(task, workspace):
        suite = unittest.TestSuite()
        suite.addTest(unittest.defaultTestLoader.loadTestsFromName(
            "server.tests.test_stage127_worker_safeguards.WorkerSafeguardTests.test_digest_is_recomputed_persisted_and_mismatch_rejected_with_budget_refund"))
        suite.addTest(unittest.defaultTestLoader.loadTestsFromName(
            "server.tests.test_stage128_review_consumer.ReviewConsumerTests.test_worker_completion_auto_claims_reviews_and_records_outcome"))
        import io
        started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        stream = io.StringIO(); res = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
        finished = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        tests = {"tests_run": res.testsRun, "failures": len(res.failures), "errors": len(res.errors), "passed": res.wasSuccessful()}
        scan_text = "\n".join([stream.getvalue(), task["instruction"], json.dumps(task["requirement_ids"])])
        scan_hits = ai_tools.SECRET_RE.findall(scan_text)
        source_digests = {"worker": sha_file(ROOT / "server/collaboration_worker.py"),
                          "reviewer": sha_file(ROOT / "server/live_reviewer.py"),
                          "controller": sha_file(ROOT / "server/collaboration_controller.py"),
                          "hardening": sha_file(ROOT / "server/collaboration_hardening.py")}
        test_names = ["server.tests.test_stage127_worker_safeguards.WorkerSafeguardTests.test_digest_is_recomputed_persisted_and_mismatch_rejected_with_budget_refund",
                      "server.tests.test_stage128_review_consumer.ReviewConsumerTests.test_worker_completion_auto_claims_reviews_and_records_outcome"]
        payload = {"task_id": task["work_item_id"], "worker_id": task["worker_id"], "fencing_token": task["fencing_token"],
                   "instruction_received": task["instruction"], "requirement_ids": task["requirement_ids"],
                   "real_tests": tests, "test_names": test_names, "test_scope": "bounded in-process regression tests of worker safeguards and automatic review consumer",
                   "started_at": started, "finished_at": finished, "failure_details": [str(x[1])[-1000:] for x in list(res.failures) + list(res.errors)],
                   "test_output": stream.getvalue()[-4000:], "source_digests": source_digests,
                   "source_revision": "ergynth-source-sha256:" + hashlib.sha256(json.dumps(source_digests, sort_keys=True).encode()).hexdigest(),
                   "candidate_revision": os.environ.get("GITHUB_SHA") or "local-uncommitted:no-git-head",
                   "credential_scan": {"scanner_id": "ergynth-ai-tools.SECRET_RE", "ruleset": "SECRET_RE", "scope": "test_output+instruction+requirement_ids",
                                        "executed_at": finished, "exit_status": 0, "findings_count": len(scan_hits),
                                        "findings_redacted": ["<redacted-secret-pattern>"] * len(scan_hits), "artifact_digest_pending": True},
                   "adaptive_plan": {"instruction": task["instruction"],
                                      "classified_actions": sorted({k for k in ("evidence", "provenance", "credential_scan", "tests", "independent_verification") if k.replace("_", " ") in task["instruction"].lower() or k in task["instruction"].lower()}) or ["bounded_verification"]},
                   "execution_authority": {"worker_id": task["worker_id"], "fencing_token": task["fencing_token"], "work_item_id": task["work_item_id"]}}
        rel = "evidence/" + task["work_item_id"] + ".json"
        full = os.path.join(workspace, rel); os.makedirs(os.path.dirname(full), exist_ok=True)
        data = json.dumps(payload, sort_keys=True, indent=1).encode()
        with open(full, "wb") as fh: fh.write(data)
        return {"evidence_reference": rel, "evidence_digest": "sha256:" + hashlib.sha256(data).hexdigest(), "output": payload}
    worker, _ = cw.CollaborationWorker.register(conn, tenant, "worker-stage129", ["engineering"], {"engineering": handler},
                                                lease_seconds=120, budget_amount=4, heartbeat_interval=1.0)
    specs = []
    if os.environ.get("OPENCODE_GO_API_KEY"):
        specs.append({"kind": "opencode_go", "model": "gpt-5.6-luna", "key_env": "OPENCODE_GO_API_KEY"})
    if os.environ.get("OPENROUTER_API_KEY"):
        specs.append({"kind": "openrouter", "model": "deepseek/deepseek-chat-v3-0324:free", "key_env": "OPENROUTER_API_KEY"})
    ev["provider_specs"] = [{"kind": s["kind"], "model": s["model"], "key_ref": "env:" + s["key_env"]} for s in specs]
    if not specs:
        ev["status"] = "BLOCKED_CREDENTIAL"; ev["error"] = "no authorised provider credential"
    else:
        chain = HI.ProviderChain.from_specs(specs)
        reviewer = LR.LiveReviewer(chain, reviewer_id="kai:live-reviewer", max_retries=2, timeout=90.0)
        for i in range(1, 4):
            it = {"iteration": i}
            work = worker.run_once(cycle_id=cycle["id"])
            it["worker"] = work
            if not work.get("executed"):
                ev["iterations"].append(it); break
            reviews = LR.process_review_outbox(conn, tenant, cycle["id"], reviewer, max_events=5)
            it["automatic_reviews"] = reviews
            ev["iterations"].append(it)
            outcomes = [r.get("outcome") for r in reviews if r.get("outcome")]
            if not outcomes or outcomes[-1] == "ACCEPTED":
                break
            if outcomes[-1] in ("REJECTED", "BLOCKED_CREDENTIAL", "BLOCKED_PROVIDER", "RATE_LIMITED", "EXECUTION_UNAVAILABLE", "TIMED_OUT", "CANCELLED"):
                break
        ev["cycle"] = ac.get_cycle(conn, tenant, cycle["id"])
        ev["events_count"] = len(ac.events(conn, tenant, cycle["id"]))
        ev["outbox"] = ctrl.pending_outbox(conn, tenant, cycle["id"])
        all_reviews = [r for it in ev["iterations"] for r in (it.get("automatic_reviews") or [])]
        ev["status"] = "AUTOMATIC_LIVE_COLLABORATION_EXECUTED"
        ev["live_inference_demonstrated"] = any(bool(r.get("genuine")) for r in all_reviews)
        ev["automatic_review_demonstrated"] = len(all_reviews) > 0
        ev["corrective_execution_demonstrated"] = len(ev["iterations"]) > 1 and any(it.get("worker", {}).get("executed") for it in ev["iterations"][1:])
        ev["review_accepted"] = any(r.get("outcome") == "ACCEPTED" for r in all_reviews)
        receipt_path = os.environ.get("ERGYNTH_INDEPENDENT_RECEIPT", "")
        receipt = {}
        if receipt_path and os.path.isfile(receipt_path):
            try: receipt = json.load(open(receipt_path))
            except Exception: receipt = {}
        ev["independent_verification"] = {"receipt_present": bool(receipt), "receipt": {k: receipt.get(k) for k in ("verifier_id", "runner_id", "candidate_revision", "evidence_digest", "status")} if receipt else None,
                                           "reason": "verified external receipt" if receipt.get("status") == "passed" else "independent trusted runner receipt not provided"}
        ev["independent_verification_passed"] = bool(receipt.get("status") == "passed" and receipt.get("evidence_digest") and receipt.get("verifier_id") != "worker-stage129")
        ev["cycle_terminal_success"] = bool((ev.get("cycle") or {}).get("status") == "completed")
        ev["qualified_cycle"] = bool(ev["review_accepted"] and ev["independent_verification_passed"] and ev["cycle_terminal_success"])
    outpath = ROOT / "docs" / "evidence" / "stage129-live-collaboration.json"
    outpath.parent.mkdir(parents=True, exist_ok=True)
    outpath.write_text(json.dumps(ev, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": ev.get("status"), "qualified_cycle": ev.get("qualified_cycle"),
                      "iterations": len(ev.get("iterations", [])),
                      "outcomes": [r.get("outcome") for it in ev.get("iterations", []) for r in (it.get("automatic_reviews") or [])],
                      "providers": [(r.get("provider"), r.get("model"), r.get("genuine")) for it in ev.get("iterations", []) for r in (it.get("automatic_reviews") or [])],
                      "cycle_status": (ev.get("cycle") or {}).get("status"), "error": ev.get("error")}, sort_keys=True))
    if args.mode == "qualification":
        ok = bool(ev.get("qualified_cycle"))
    else:
        ok = bool(ev.get("live_inference_demonstrated") and ev.get("automatic_review_demonstrated"))
    ev["exit_semantics"] = {"mode": args.mode, "exit_success": ok}
    outpath.write_text(json.dumps(ev, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
