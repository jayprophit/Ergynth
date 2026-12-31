#!/usr/bin/env python3
"""Stage 166: real multi-process scheduler qualification and crash/restart reconciliation."""
import json, multiprocessing as mp, os, tempfile, time
from server import persistent_execution as pe, persistent_scheduler as ps

REQS = ["app", "backend", "bridge"]
JOBS_OK = [{"name": n, "conclusion": "success"} for n in REQS]


def _waiting(store, task_id, commit):
    row = store.register("t1", task_id, "jayprophit/Ergynth", commit, "b" * 64, "ci.yml", REQS)
    store.transition(row["id"], "t1", "AUTHORIZED")
    store.transition(row["id"], "t1", "DISPATCHED")
    return store.record_dispatch(row["id"], "t1", "run-" + task_id, commit, REQS)


def _scheduler_worker(path, root, worker_name, result_path, mode):
    try:
        store = pe.PersistentExecutionStore(path)
        sched = ps.PersistentReconciliationScheduler(store, max_failures=3, claim_ttl_seconds=2)
        if mode == "resolve":
            def resolver(task):
                open(os.path.join(root, "invoked-%s-%s" % (worker_name, task["id"])), "w").write("1")
                time.sleep(0.05)
                return {"status": "success", "jobs": JOBS_OK, "observed_commit": task["expected_commit"]}
        else:
            def resolver(task):
                open(os.path.join(root, "poll-%s-%s" % (worker_name, task["id"])), "w").write("1")
                return None
        result = sched.tick("t1", resolver, max_tasks=10)
        store.close()
        open(result_path, "w").write(json.dumps(result))
    except Exception as exc:
        open(result_path, "w").write(json.dumps({"error": type(exc).__name__ + ": " + str(exc)}))


def _claim_and_crash(path, eid, marker):
    store = pe.PersistentExecutionStore(path)
    token = store.claim_reconciliation(eid, "t1", "crashed-scheduler", ttl_seconds=1)
    open(marker, "w").write(token)
    os._exit(0)  # Simulate abrupt process termination while holding the claim; no release.


def _run(target, args, timeout=30):
    p = mp.Process(target=target, args=args); p.start(); p.join(timeout)
    if p.is_alive():
        p.terminate(); p.join(5); raise RuntimeError("worker timeout")
    return p.exitcode


def main():
    root = tempfile.mkdtemp(prefix="stage166-scheduler-")
    path = os.path.join(root, "execution.db")
    store = pe.PersistentExecutionStore(path)
    report = {"schema": "ergynth.stage166.scheduler-multiprocess/1", "checks": {}}

    # 1. Four concurrent scheduler processes process four waiting tasks exactly once each.
    tasks = [_waiting(store, "task-%d" % i, str(i) * 64) for i in range(1, 5)]
    procs, files = [], []
    for i in range(4):
        rf = os.path.join(root, "sched-%d.json" % i); files.append(rf)
        procs.append(mp.Process(target=_scheduler_worker, args=(path, root, "s%d" % i, rf, "resolve")))
    [p.start() for p in procs]; [p.join(45) for p in procs]
    results = [json.load(open(f)) for f in files]
    reconciled = [o["id"] for r in results for o in r.get("outcomes", []) if o.get("outcome") == "reconciled"]
    states = [store._row(t["id"], "t1")["state"] for t in tasks]
    invoked_once = all(sum(1 for n in os.listdir(root) if n.startswith("invoked-") and n.endswith("-" + t["id"])) == 1 for t in tasks)
    report["checks"]["concurrent_schedulers_exclusive_reconciliation"] = (
        sorted(reconciled) == sorted(t["id"] for t in tasks) and len(reconciled) == 4 and
        all(s == "AWAITING_ACCEPTANCE" for s in states) and invoked_once)
    report["concurrent_outcomes"] = results

    # 2. Scheduler exits while external pending; a fresh scheduler process resumes and advances.
    resumed = _waiting(store, "task-resume", "e" * 64)
    rf1 = os.path.join(root, "resume-wait.json")
    _run(_scheduler_worker, (path, root, "waiter", rf1, "wait"), 30)
    st_mid = store._row(resumed["id"], "t1")["state"]
    rf2 = os.path.join(root, "resume-resolve.json")
    _run(_scheduler_worker, (path, root, "resumer", rf2, "resolve"), 30)
    st_end = store._row(resumed["id"], "t1")["state"]
    report["checks"]["scheduler_restart_resumes_durable_wait"] = st_mid == "WAITING_EXTERNAL" and st_end == "AWAITING_ACCEPTANCE"

    # 3. Scheduler process crashes while holding reconciliation claim; expiry permits recovery without duplicate side effect.
    crashed = _waiting(store, "task-crash", "f" * 64)
    marker = os.path.join(root, "claim-token.txt")
    _run(_claim_and_crash, (path, crashed["id"], marker), 30)
    claimed_state = store._row(crashed["id"], "t1")["checkpoint"].get("reconcile_owner")
    time.sleep(1.2)
    rf3 = os.path.join(root, "crash-recover.json")
    _run(_scheduler_worker, (path, root, "recoverer", rf3, "resolve"), 30)
    crash_result = json.load(open(rf3))
    recovered_state = store._row(crashed["id"], "t1")["state"]
    report["checks"]["crashed_scheduler_claim_recovered_after_expiry"] = (
        claimed_state == "crashed-scheduler" and os.path.exists(marker) and
        any(o.get("id") == crashed["id"] and o.get("outcome") == "reconciled" for o in crash_result.get("outcomes", [])) and
        recovered_state == "AWAITING_ACCEPTANCE")

    # 4. Two schedulers starting with an active unexpired claim: exactly one proceeds.
    contested = _waiting(store, "task-contested", "9" * 64)
    token = store.claim_reconciliation(contested["id"], "t1", "holder", ttl_seconds=60)
    rf4 = os.path.join(root, "contested.json")
    _run(_scheduler_worker, (path, root, "contender", rf4, "resolve"), 30)
    cresult = json.load(open(rf4))
    still_waiting = store._row(contested["id"], "t1")["state"] == "WAITING_EXTERNAL"
    store.release_reconciliation(contested["id"], "t1", "holder", token)
    report["checks"]["active_claim_excludes_other_scheduler_process"] = (
        any(o.get("outcome") == "skipped_claim" for o in cresult.get("outcomes", [])) and still_waiting)

    store.close()
    report["passed"] = all(report["checks"].values())
    report["processes_executed"] = 4 + 1 + 1 + 1 + 1 + 1
    print(json.dumps(report, indent=1, sort_keys=True))
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
