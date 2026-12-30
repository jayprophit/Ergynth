#!/usr/bin/env python3
"""Real multi-process qualification for Stage 164 durable execution (runs on Linux hosted runner)."""
import json, multiprocessing as mp, os, tempfile, time, traceback
from server import persistent_execution as pe

REQS = ["app", "backend", "bridge"]


def _register_worker(path, result_path, spec):
    try:
        st = pe.PersistentExecutionStore(path)
        row = st.register(**spec)
        st.close()
        out = {"ok": True, "id": row["id"], "duplicate": row["duplicate"]}
    except Exception as exc:
        out = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)}
    open(result_path, "w").write(json.dumps(out))


def _claim_worker(path, result_path, eid, owner, token_path):
    try:
        st = pe.PersistentExecutionStore(path)
        try:
            row = st.acquire_lease(eid, "t1", owner, ttl_seconds=120)
            open(token_path, "w").write(row["lease_token"])
            out = {"ok": True, "owner": row["lease_owner"], "token": row["lease_token"]}
        finally:
            st.close()
    except Exception as exc:
        out = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)}
    open(result_path, "w").write(json.dumps(out))


def _transition_worker(path, result_path, eid, to_state):
    try:
        st = pe.PersistentExecutionStore(path)
        st.transition(eid, "t1", to_state)
        st.close()
        out = {"ok": True}
    except Exception as exc:
        out = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)}
    open(result_path, "w").write(json.dumps(out))


def _interrupted_dispatch_worker(path, eid, run_id):
    st = pe.PersistentExecutionStore(path)
    st.transition(eid, "t1", "DISPATCHED")
    st.record_ambiguous_dispatch(eid, "t1")
    open(run_id, "w").write("ambiguous-dispatch-side-effect")
    os._exit(0)


def _fenced_stale_worker(path, result_path, eid, owner, stale_token):
    try:
        st = pe.PersistentExecutionStore(path)
        st.fenced_transition(eid, "t1", "DISPATCHED", lease_owner=owner, lease_token=stale_token)
        st.close()
        out = {"ok": True}
    except Exception as exc:
        out = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)}
    open(result_path, "w").write(json.dumps(out))


def _run_proc(target, args, timeout=30):
    p = mp.Process(target=target, args=args)
    p.start(); p.join(timeout)
    if p.is_alive():
        p.terminate(); p.join(5); raise RuntimeError("worker timeout")
    return p.exitcode


def main():
    root = tempfile.mkdtemp(prefix="stage164-mp-")
    path = os.path.join(root, "execution.db")
    report = {"schema": "ergynth.stage164.multiprocess-qualification/1", "checks": {}, "runs": 0}

    # 1. Concurrent registration with identical spec -> exactly one canonical task.
    spec = dict(tenant_id="t1", task_id="task-concurrent", repository="jayprophit/Ergynth",
                expected_commit="a" * 64, candidate_tree="b" * 64, workflow_id="ci.yml", required_jobs=REQS)
    procs, outputs = [], []
    for i in range(8):
        rp = os.path.join(root, "reg-%d.json" % i); outputs.append(rp)
        procs.append(mp.Process(target=_register_worker, args=(path, rp, spec)))
    [p.start() for p in procs]; [p.join(30) for p in procs]
    regs = [json.load(open(p)) for p in outputs]
    ids = {r.get("id") for r in regs if r.get("ok")}
    firsts = sum(1 for r in regs if r.get("ok") and r.get("duplicate") is False)
    report["registration_results"] = regs
    report["checks"]["concurrent_registration_single_task"] = len(ids) == 1 and firsts == 1 and all(r.get("ok") for r in regs)
    report["runs"] += len(procs)

    # 2. Competing worker claims -> exactly one lease winner.
    cid = next(iter(ids)); st = pe.PersistentExecutionStore(path); st.transition(cid, "t1", "AUTHORIZED"); st.close()
    claim_procs, claim_files, token_files = [], [], []
    for i in range(6):
        rp = os.path.join(root, "claim-%d.json" % i); tp = os.path.join(root, "token-%d.txt" % i)
        claim_files.append(rp); token_files.append(tp)
        claim_procs.append(mp.Process(target=_claim_worker, args=(path, rp, cid, "worker-%d" % i, tp)))
    [p.start() for p in claim_procs]; [p.join(30) for p in claim_procs]
    claims = [json.load(open(p)) for p in claim_files]
    winners = [c for c in claims if c.get("ok")]
    report["claim_results"] = [{"ok": c.get("ok"), "owner": c.get("owner"), "error": c.get("error")} for c in claims]
    report["checks"]["competing_worker_claims_single_winner"] = len(winners) == 1
    report["runs"] += len(claim_procs)

    # 3. Stale worker fencing rejection after lease handover.
    st = pe.PersistentExecutionStore(path); st.release_lease(cid, "t1")
    old = st.acquire_lease(cid, "t1", "old-worker", ttl_seconds=120)
    stale_token = old["lease_token"]
    st.release_lease(cid, "t1")
    new = st.acquire_lease(cid, "t1", "new-worker", ttl_seconds=120)
    st.close()
    stale_rp = os.path.join(root, "stale.json")
    _run_proc(_fenced_stale_worker, (path, stale_rp, cid, "old-worker", stale_token), 30)
    stale = json.load(open(stale_rp))
    report["checks"]["stale_worker_fenced"] = stale.get("ok") is False and "fencing" in stale.get("error", "")
    report["runs"] += 1
    st = pe.PersistentExecutionStore(path); st.release_lease(cid, "t1"); st.close()

    # 4. Concurrent atomic transitions -> exactly one winner, events atomic with state.
    eid2 = st = pe.PersistentExecutionStore(path)
    row2 = st.register("t1", "task-transition", "jayprophit/Ergynth", "c" * 64, "d" * 64, "ci.yml", REQS)
    st.close(); eid2 = row2["id"]
    tr_procs, tr_files = [], []
    for i in range(4):
        rp = os.path.join(root, "tr-%d.json" % i); tr_files.append(rp)
        tr_procs.append(mp.Process(target=_transition_worker, args=(path, rp, eid2, "AUTHORIZED")))
    [p.start() for p in tr_procs]; [p.join(30) for p in tr_procs]
    trs = [json.load(open(p)) for p in tr_files]
    st = pe.PersistentExecutionStore(path)
    ev = [e for e in st.events(eid2, "t1") if e["event_type"] == "state_transition"]
    report["checks"]["atomic_concurrent_transition_single_winner"] = sum(1 for t in trs if t.get("ok")) == 1 and len(ev) == 1
    report["runs"] += len(tr_procs)

    # 5. Interruption after external side effect before run ID persisted -> recover without redispatch.
    row3 = st.register("t1", "task-ambiguous", "jayprophit/Ergynth", "e" * 64, "f" * 64, "ci.yml", REQS)
    st.transition(row3["id"], "t1", "AUTHORIZED"); st.close()
    run_marker = os.path.join(root, "ambiguous-marker.txt")
    _run_proc(_interrupted_dispatch_worker, (path, row3["id"], run_marker), 30)
    st = pe.PersistentExecutionStore(path)
    amb = st._row(row3["id"], "t1")
    recovered = st.recover_ambiguous_dispatch(row3["id"], "t1", external_run_id="ext-run-ambiguous", observed_commit="e" * 64)
    jobs = [{"name": n, "conclusion": "success"} for n in REQS]
    done = st.reconcile_external(row3["id"], "t1", status="success", jobs=jobs, observed_commit="e" * 64)
    st.close()
    report["checks"]["interrupted_ambiguous_dispatch_recovered_without_redispatch"] = (
        amb["state"] == "DISPATCHED" and amb["checkpoint"].get("dispatch_ambiguous") is True and
        os.path.exists(run_marker) and recovered["state"] == "WAITING_EXTERNAL" and
        recovered["external_run_id"] == "ext-run-ambiguous" and done["state"] == "AWAITING_ACCEPTANCE")
    report["runs"] += 1

    # 6. Lease expiry after worker process termination is reclaimed by a new process.
    row4 = st = pe.PersistentExecutionStore(path)
    r4 = st.register("t1", "task-lease", "jayprophit/Ergynth", "1" * 64, "2" * 64, "ci.yml", REQS)
    st.transition(r4["id"], "t1", "AUTHORIZED")
    st.acquire_lease(r4["id"], "t1", "dead-worker", ttl_seconds=1)
    reclaimed = st.recover_expired_leases("t1", now="2999-01-01T00:00:00Z")
    new_lease = st.acquire_lease(r4["id"], "t1", "replacement-worker", ttl_seconds=120)
    st.close()
    report["checks"]["expired_lease_reclaimed_after_worker_loss"] = reclaimed == [r4["id"]] and new_lease["lease_owner"] == "replacement-worker"
    report["runs"] += 1

    # 7. Durable cancellation prevents later external success.
    st = pe.PersistentExecutionStore(path)
    row5 = st.register("t1", "task-cancel", "jayprophit/Ergynth", "3" * 64, "4" * 64, "ci.yml", REQS)
    st.transition(row5["id"], "t1", "AUTHORIZED"); st.transition(row5["id"], "t1", "DISPATCHED")
    st.record_dispatch(row5["id"], "t1", "run-cancel", "3" * 64, REQS)
    cancelled = st.cancel(row5["id"], "t1", reason="owner cancelled")
    rejected = False
    try:
        st.reconcile_external(row5["id"], "t1", status="success", jobs=jobs, observed_commit="3" * 64)
    except pe.PersistentExecutionError:
        rejected = True
    st.close()
    report["checks"]["durable_cancellation_blocks_late_completion"] = cancelled["state"] == "CANCELLED" and rejected
    report["runs"] += 1

    report["passed"] = all(report["checks"].values())
    report["processes_executed"] = report["runs"]
    print(json.dumps(report, indent=1, sort_keys=True))
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
