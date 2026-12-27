#!/usr/bin/env python3
"""CI check for the requirements registry (POL-WP-003). Standard library only.

Fails when the registry is invalid, IDs are duplicated, a status is not in the
vocabulary, references do not resolve, scope changed without updating the lock,
or docs/REQUIREMENTS.md differs from the generated board.
"""
import os, sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, root)
from server import requirements as R

reg = R.load_registry(os.path.join(root, "requirements/registry.json"))
fails = R.validate_registry(reg, root=root)
before = open(os.path.join(root, "docs/REQUIREMENTS.md"), encoding="utf8").read()
# run the generator in-process (the phone runtime has no subprocesses)
_gen = os.path.join(root, "tools/gen-requirements-board.py")
exec(compile(open(_gen, encoding="utf8").read(), _gen, "exec"), {"__name__": "__main__", "__file__": _gen})
after = open(os.path.join(root, "docs/REQUIREMENTS.md"), encoding="utf8").read()
if before != after:
    fails.append("docs/REQUIREMENTS.md is stale: run tools/gen-requirements-board.py")
summary = R.summary(reg)
if fails:
    print("REQUIREMENTS CHECK FAILED:")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("requirements check OK:", summary["total"], "requirements,", summary["work_packages"], "work packages")
