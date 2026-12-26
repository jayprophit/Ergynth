import os, json, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"

def key(e):
    return (e.get("tag"), e.get("class",""), (e.get("text","") or "")[:40])

for name, sub in [("start",""),("privacy","routes/privacy"),("new","routes/new"),("about","routes/about"),("terms","routes/terms")]:
    A = json.load(open(os.path.join(base,"capture",sub,"capture.json"),encoding="utf-8")).get("outline",[])
    B = json.load(open(os.path.join(base,"checks","round-0",sub,"capture.json"),encoding="utf-8")).get("outline",[])
    print("="*70); print(name, "outline lens", len(A), len(B))
    ma = {key(e): e for e in A}; mb = {key(e): e for e in B}
    for k in sorted(set(ma)|set(mb), key=lambda k: str(k)):
        a, b = ma.get(k), mb.get(k)
        if a is None or b is None:
            print("  MISSING", "orig" if a else "build", k)
            continue
        diffs = {}
        for f in ("box","font","color","background","display","flex","border","radius"):
            if f == "box":
                for bf in set(a.get("box",{}))|set(b.get("box",{})):
                    av, bv = a.get("box",{}).get(bf), b.get("box",{}).get(bf)
                    if av!=bv: diffs["box."+bf]=(av,bv)
            elif a.get(f)!=b.get(f):
                diffs[f]=(str(a.get(f))[:80],str(b.get(f))[:80])
        if diffs:
            print("  DIFF", k, diffs)
