#!/usr/bin/env python3
"""Check project-profile manifest or execute one argv-only profile phase in a checkout."""
import argparse, json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server import project_profiles as pp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check-manifest", action="store_true")
    ap.add_argument("--project")
    ap.add_argument("--phase", default="test")
    ap.add_argument("--root", default=os.getcwd())
    ap.add_argument("--plan-only", action="store_true")
    ap.add_argument("--commit")
    ap.add_argument("--timeout", type=float, default=600.0)
    ap.add_argument("--output")
    a = ap.parse_args()
    if a.check_manifest:
        v = pp.validate_manifest(); print(json.dumps(v, sort_keys=True)); raise SystemExit(0 if v["ok"] else 1)
    if not a.project:
        raise SystemExit("--project or --check-manifest required")
    plan = pp.plan(a.project, a.phase)
    if a.plan_only:
        print(json.dumps(plan, sort_keys=True, indent=1))
        raise SystemExit(0 if plan["availability"]["available"] or a.project in ("genesis", "agent_bridge", "aetherius_os", "mat") else 1)
    if not plan["availability"]["available"]:
        out = {"ok": False, "status": "missing_toolchain", "plan": plan}
    else:
        out = pp.execute_plan(plan, a.root, timeout=a.timeout, commit_sha=a.commit)
    text = json.dumps(out, sort_keys=True, indent=1)
    if a.output:
        os.makedirs(os.path.dirname(a.output) or ".", exist_ok=True)
        with open(a.output, "w", encoding="utf-8") as fh: fh.write(text + "\n")
    print(text)
    raise SystemExit(0 if out.get("ok") else 1)


if __name__ == "__main__":
    main()
