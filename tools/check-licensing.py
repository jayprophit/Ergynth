#!/usr/bin/env python3
"""CI licence gate (LIC-009). Standard library only.

Fails when:
  * LICENSE / LICENSING.md / docs/THIRD-PARTY-NOTICES.md are missing,
  * a commercial font extension (.otf / .ttf) is present under app/public,
  * every shipped font has a matching OFL notice in app/public/fonts/licenses,
  * app/node_modules is tracked,
  * app/sbom.cdx.json is missing or does not list every package in package-lock.json.
"""
import json, os, re, sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

def need(rel, needle=None):
    p = os.path.join(root, rel)
    if not os.path.isfile(p):
        fails.append("missing " + rel); return ""
    text = open(p, encoding="utf8", errors="replace").read()
    if needle and needle not in text:
        fails.append(rel + " does not contain " + repr(needle))
    return text

need("LICENSE", "MIT License")
need("LICENSING.md")
need("docs/THIRD-PARTY-NOTICES.md", "SIL OFL 1.1")

public = os.path.join(root, "app/public")
for dirpath, _dirs, files in os.walk(public):
    for f in files:
        if f.lower().endswith((".otf", ".ttf")):
            fails.append("commercial font extension under app/public: " + os.path.relpath(os.path.join(dirpath, f), root))

fonts_dir = os.path.join(public, "fonts")
lic_dir = os.path.join(fonts_dir, "licenses")
# file-stem → (human family, upstream OFL file)
expected = {"editorial-new": ("Instrument Serif", "InstrumentSerif-OFL.txt"),
            "editorial-old": ("Newsreader", "Newsreader-OFL.txt"),
            "suisse-mono": ("JetBrains Mono", "JetBrainsMono-OFL.txt")}
if not os.path.isdir(fonts_dir):
    fails.append("missing app/public/fonts")
else:
    woff = [f for f in os.listdir(fonts_dir) if f.endswith(".woff2")]
    for stem, (fam, ofl_name) in expected.items():
        if not any(f.startswith(stem) for f in woff):
            fails.append("no .woff2 files for " + fam + " (" + stem + "-*.woff2) in app/public/fonts")
        ofl = os.path.join(lic_dir, ofl_name)
        if not os.path.isfile(ofl):
            fails.append("missing OFL text for " + fam + " (app/public/fonts/licenses/" + ofl_name + ")")
        elif "SIL OPEN FONT LICENSE" not in open(ofl, encoding="utf8", errors="replace").read().upper():
            fails.append("OFL text for " + fam + " does not contain the SIL Open Font License")

if os.path.isdir(os.path.join(root, "app/node_modules")):
    fails.append("app/node_modules must not be tracked (runs npm ci instead)")

lock = json.load(open(os.path.join(root, "app/package-lock.json"), encoding="utf8"))
lock_names = set()
for path, meta in (lock.get("packages") or {}).items():
    if not path:
        continue
    lock_names.add(meta.get("name") or path.split("node_modules/")[-1])
sb = os.path.join(root, "app/sbom.cdx.json")
if not os.path.isfile(sb):
    fails.append("missing app/sbom.cdx.json (run tools/generate-sbom.py)")
else:
    data = json.load(open(sb, encoding="utf8"))
    have = {c.get("name") for c in data.get("components", [])}
    missing = sorted(lock_names - have)
    if missing:
        fails.append("SBOM is stale; missing " + ", ".join(missing[:5]))
    if data.get("bomFormat") != "CycloneDX":
        fails.append("SBOM is not CycloneDX")

if fails:
    print("LICENCE GATE FAILED:")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("licence gate OK: MIT licence, notices,", len(lock_names), "SBOM components, no commercial fonts, node_modules untracked")
