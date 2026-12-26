import json, os
root = r"C:\Users\jpowe\Desktop\projects\polsia free v1"

def load(p):
    with open(p, encoding='utf-8') as f: return json.load(f)

def walk(a, b, path=""):
    out=[]
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a)|set(b)):
            if k not in a: out.append((path+"/"+k,"MISSING in ours", b[k]))
            elif k not in b: out.append((path+"/"+k,"EXTRA in ours", a[k]))
            else: out += walk(a[k], b[k], path+"/"+k)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a)!=len(b): out.append((path, "LEN ours=%d orig=%d"%(len(a),len(b)), ""))
        for i,(x,y) in enumerate(zip(a,b)):
            out += walk(x,y,path+f"[{i}]")
    else:
        if a!=b: out.append((path, repr(a), repr(b)))
    return out

for label, rp in [("start", ""), ("privacy","routes/privacy"), ("new","routes/new"), ("terms","routes/terms"), ("about","routes/about")]:
    ap = os.path.join(root, "checks","round-0", rp, "capture.json") if rp else os.path.join(root,"checks","round-0","capture.json")
    bp = os.path.join(root, "capture", rp, "capture.json") if rp else os.path.join(root,"capture","capture.json")
    a=load(ap); b=load(bp)
    diffs = walk(a,b)
    print(f"===== {label}: {len(diffs)} value diffs =====")
    for p,x,y in diffs[:60]:
        sx=str(x); sy=str(y)
        print(f"  {p}: ours={sx[:90]} orig={sy[:90]}")
