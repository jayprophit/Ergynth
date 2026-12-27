"""Authoritative requirements-registry loading and consistency validation.

Used by CI (tools/check-requirements.py), the API summary and tests so totals
are always derived from requirements/registry.json — never duplicated as
hardcoded expectations in unrelated tests.
"""
from __future__ import annotations

import hashlib
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY_PATH = os.path.join(ROOT, "requirements", "registry.json")
LOCK_PATH = os.path.join(ROOT, "requirements", "registry.lock.json")
REQUIRED_FIELDS = ("id", "title", "status")
ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+$")
REF_RE = re.compile(r"\b(?:POL|WP)-[A-Z0-9-]+\b")


def load_registry(path: str | None = None) -> dict:
    with open(path or REGISTRY_PATH, encoding="utf8") as fh:
        return json.load(fh)


def load_lock(path: str | None = None) -> dict | None:
    try:
        with open(path or LOCK_PATH, encoding="utf8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return None


def requirement_ids(reg: dict) -> list[str]:
    return [r.get("id", "") for wp in reg.get("work_packages", []) for r in wp.get("requirements", [])]


def ids_digest(ids) -> str:
    return hashlib.sha256(("\n".join(sorted(ids)) + "\n").encode("utf8")).hexdigest()


def summary(reg: dict) -> dict:
    counts: dict[str, int] = {}
    for wp in reg.get("work_packages", []):
        for r in wp.get("requirements", []):
            counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"total": sum(counts.values()), "work_packages": len(reg.get("work_packages", [])),
            "statuses": counts, "weights": reg.get("status_weights", {}), "updated": reg.get("updated", "")}


def validate_registry(reg: dict, *, root: str | None = None, lock: dict | None = None,
                      check_lock: bool = True) -> list[str]:
    fails: list[str] = []
    if not isinstance(reg, dict):
        return ["registry must be a JSON object"]
    weights = reg.get("status_weights")
    if not isinstance(weights, dict) or not weights:
        fails.append("status_weights must be a non-empty object")
        weights = {}
    for st, w in weights.items():
        if isinstance(w, bool) or not isinstance(w, (int, float)) or not (0 <= float(w) <= 1):
            fails.append("status weight %r must be numeric 0..1" % st)
    if weights and "COMPLETE" in weights and float(weights["COMPLETE"]) != 1.0:
        fails.append("COMPLETE status weight must equal 1.0")
    wps = reg.get("work_packages")
    if not isinstance(wps, list) or not wps:
        return fails + ["work_packages must be a non-empty list"]
    seen_ids: set[str] = set()
    seen_wp: set[str] = set()
    refs: list[tuple[str, str]] = []
    for wp in wps:
        wid = wp.get("id") if isinstance(wp, dict) else None
        if not isinstance(wid, str) or not wid:
            fails.append("work package missing id")
            continue
        if wid in seen_wp:
            fails.append("duplicate work package id " + wid)
        seen_wp.add(wid)
        if not str(wp.get("title") or "").strip():
            fails.append(wid + " has no title")
        reqs = wp.get("requirements")
        if not isinstance(reqs, list) or not reqs:
            fails.append(wid + " has no requirements")
            continue
        for r in reqs:
            if not isinstance(r, dict):
                fails.append(wid + " contains a non-object requirement")
                continue
            rid = r.get("id")
            if not isinstance(rid, str) or not ID_RE.match(rid):
                fails.append("invalid requirement id %r in %s" % (rid, wid))
                continue
            if rid in seen_ids:
                fails.append("duplicate id " + rid)
            seen_ids.add(rid)
            for field in REQUIRED_FIELDS:
                if not str(r.get(field) or "").strip():
                    fails.append(rid + " missing required field " + field)
            st = r.get("status")
            if st not in weights:
                fails.append("unknown status %r on %s" % (st, rid))
            for link_key in ("parent", "depends_on", "dependencies", "children"):
                val = r.get(link_key)
                if val is None:
                    continue
                items = val if isinstance(val, list) else [val]
                for ref in items:
                    if not isinstance(ref, str):
                        fails.append("%s %s reference must be a string" % (rid, link_key))
                    else:
                        refs.append((rid + ":" + link_key, ref))
            ev = str(r.get("evidence") or "")
            for ref in REF_RE.findall(ev):
                if ref.startswith("POL-") and ref not in ("POLSIA",):
                    refs.append((rid + ":evidence", ref))
    # resolve parent/dependency/evidence references (require referenced workspace paths exist where explicit)
    for where, ref in refs:
        if ref in seen_ids or ref in seen_wp:
            continue
        if where.endswith(":evidence"):
            # Evidence strings often contain historical requirement IDs; fail only on
            # explicit requirement-looking references absent from the registry.
            fails.append("unresolved evidence reference %s in %s" % (ref, where.split(":")[0]))
        else:
            fails.append("unresolved reference %s in %s" % (ref, where))
    # work-package dependency graph, if present
    graph: dict[str, list[str]] = {}
    for wp in wps:
        for key in ("depends_on", "dependencies"):
            for dep in (wp.get(key) or []) if isinstance(wp.get(key), list) else ([wp.get(key)] if wp.get(key) else []):
                graph.setdefault(wp.get("id", ""), []).append(dep)
        for dep in graph.get(wp.get("id", ""), []):
            if dep not in seen_wp:
                fails.append("%s has unresolved dependency %s" % (wp.get("id"), dep))
    visiting, done = set(), set()
    def has_cycle(node):
        if node in done:
            return False
        if node in visiting:
            return True
        visiting.add(node)
        for dep in graph.get(node, []):
            if dep in seen_wp and has_cycle(dep):
                return True
        visiting.discard(node); done.add(node)
        return False
    for node in graph:
        if has_cycle(node):
            fails.append("work-package dependency cycle at " + node)
            break
    if check_lock:
        if lock is not None:
            lock_doc = lock
        else:
            lock_doc = load_lock(os.path.join(root, "requirements", "registry.lock.json") if root else LOCK_PATH)
        if lock_doc is not None:
            expected = lock_doc.get("ids_sha256")
            actual = ids_digest(seen_ids)
            if expected and expected != actual:
                fails.append("registry scope changed without updating requirements/registry.lock.json")
            minimum = lock_doc.get("original_preserved")
            if isinstance(minimum, int) and len(seen_ids) < minimum:
                fails.append("original permanent IDs not preserved: %d < %d" % (len(seen_ids), minimum))
    return fails
