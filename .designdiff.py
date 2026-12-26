import os, json
base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
for name, sub in [("start",""),("privacy","routes/privacy"),("new","routes/new"),("about","routes/about"),("terms","routes/terms")]:
    A = json.load(open(os.path.join(base,"capture",sub,"capture.json"),encoding="utf-8"))
    B = json.load(open(os.path.join(base,"checks","round-0",sub,"capture.json"),encoding="utf-8"))
    print("="*60); print(name)
    da, db = A.get("design",{}), B.get("design",{})
    for k in sorted(set(da)|set(db)):
        a, b = da.get(k), db.get(k)
        if a == b: continue
        if k in ("css_variables","font_faces"):
            print("  ",k,"-> differs (counts:",len(a) if a else 0,len(b) if b else 0,")")
            continue
        print("  ",k,"\n     A=",a,"\n     B=",b)
    # top-level fields that differ, compact
    for k in sorted(set(A)|set(B)):
        if k in ("design","layouts","assets","outline","text","links","forms","breakpoints","health","a11y","meta","page","viewport","title","url","lang","headings","unreadable_stylesheets"): continue
        if A.get(k)!=B.get(k): print("  TOP",k,"A=",str(A.get(k))[:200],"B=",str(B.get(k))[:200])
