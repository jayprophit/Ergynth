#!/usr/bin/env python3
"""CI check for the requirements registry (POL-WP-003). Standard library only.

Fails when the registry is invalid, an id is duplicated, a status is not in the
vocabulary, or docs/REQUIREMENTS.md differs from the generated board.
"""
import json, os, sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
reg = json.load(open(os.path.join(root, "requirements/registry.json"), encoding="utf8"))
W = reg["status_weights"]
ids, fails = set(), []
for wp in reg["work_packages"]:
    if not wp["requirements"]:
        fails.append(wp["id"] + " has no requirements")
    for r in wp["requirements"]:
        if r["id"] in ids:
            fails.append("duplicate id " + r["id"])
        ids.add(r["id"])
        if r["status"] not in W:
            fails.append("unknown status %r on %s" % (r["status"], r["id"]))
        if not r.get("title"):
            fails.append(r["id"] + " has no title")
before = open(os.path.join(root, "docs/REQUIREMENTS.md"), encoding="utf8").read()
# run the generator in-process (the phone runtime has no subprocesses)
_gen = os.path.join(root, "tools/gen-requirements-board.py")
exec(compile(open(_gen, encoding="utf8").read(), _gen, "exec"), {"__name__": "__main__", "__file__": _gen})
after = open(os.path.join(root, "docs/REQUIREMENTS.md"), encoding="utf8").read()
if before != after:
    fails.append("docs/REQUIREMENTS.md is stale: run tools/gen-requirements-board.py")
if fails:
    print("REQUIREMENTS CHECK FAILED:")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("requirements check OK:", len(ids), "requirements")
