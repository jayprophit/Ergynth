import json, os
root = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
KEYS = ["design","layouts","outline","text","headings","forms","links","a11y","meta","health"]

def load(p):
    with open(p, encoding='utf-8') as f: return json.load(f)

def walk(a, b, path=""):
    out=[]
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a)|set(b)):
            if k not in a: out.append((path+"/"+k,"<missing>", repr(b[k])[:80]))
            elif k not in b: out.append((path+"/"+k,repr(a[k])[:80],"<missing>"))
            else: out += walk(a[k], b[k], path+"/"+k)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a)!=len(b): out.append((path, f"LEN ours={len(a)} orig={len(b)}", ""))
        for i,(x,y) in enumerate(zip(a,b)):
            out += walk(x,y,path+f"[{i}]")
    else:
        if a!=b: out.append((path, str(a)[:80], str(b)[:80]))
    return out

for label, rp in [("start", ""), ("privacy","routes/privacy"), ("new","routes/new"), ("terms","routes/terms"), ("about","routes/about")]:
    ap = os.path.join(root, "checks","round-0", rp, "capture.json") if rp else os.path.join(root,"checks","round-0","capture.json")
    bp = os.path.join(root, "capture", rp, "capture.json") if rp else os.path.join(root,"capture","capture.json")
    a=load(ap); b=load(bp)
    diffs=[]
    for k in KEYS:
        diffs += walk(a.get(k), b.get(k), "/"+k)
    print(f"===== {label}: {len(diffs)} relevant diffs =====")
    for p,x,y in diffs[:80]:
        print(f"  {p}: ours={x} orig={y}")
