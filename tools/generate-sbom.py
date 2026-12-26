#!/usr/bin/env python3
"""Regenerate app/sbom.cdx.json (CycloneDX 1.5) from app/package-lock.json.

Standard library only.  Usage:  python3 tools/generate-sbom.py
"""
import datetime, json, os, uuid

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
lock = json.load(open(os.path.join(root, "app/package-lock.json"), encoding="utf8"))
pkg = json.load(open(os.path.join(root, "app/package.json"), encoding="utf8"))
comps = []
for path, meta in (lock.get("packages") or {}).items():
    if not path:
        continue
    name = meta.get("name") or path.split("node_modules/")[-1]
    ver = meta.get("version") or "0.0.0"
    comps.append({
        "type": "library", "name": name, "version": ver,
        "purl": "pkg:npm/%s@%s" % (name.replace("@", "%40").replace("/", "%2F"), ver),
        "properties": [{"name": "app:path", "value": path}],
    })
sbom = {
    "bomFormat": "CycloneDX", "specVersion": "1.5",
    "serialNumber": "urn:uuid:" + str(uuid.uuid4()), "version": 1,
    "metadata": {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tools": [{"name": "tools/generate-sbom.py", "version": "1.0"}],
        "component": {"type": "application", "name": "polsia-free-v1",
                      "version": pkg.get("version", "0.0.0"),
                      "licenses": [{"license": {"id": "MIT"}}]},
    },
    "components": sorted(comps, key=lambda c: c["name"]),
}
out = os.path.join(root, "app/sbom.cdx.json")
json.dump(sbom, open(out, "w"), indent=1)
print("wrote", out, "with", len(comps), "components")
