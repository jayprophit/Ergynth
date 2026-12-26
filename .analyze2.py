import os
from PIL import Image, ImageChops
root = r"C:\Users\jpowe\Desktop\projects\polsia free v1"

cases = [
 ("about768","routes/about",768),("about390","routes/about",390),
 ("new768","routes/new",768),("new390","routes/new",390),
 ("start768","",768),("privacy390","routes/privacy",390),
]

for label,rp,w in cases:
    if rp=="":
        a=Image.open(os.path.join(root,"checks","round-0",f"screenshot-{w}.png")).convert("RGB")
        b=Image.open(os.path.join(root,"capture",f"screenshot-{w}.png")).convert("RGB")
    else:
        a=Image.open(os.path.join(root,"checks","round-0",rp,f"screenshot-{w}.png")).convert("RGB")
        b=Image.open(os.path.join(root,"capture",rp,f"screenshot-{w}.png")).convert("RGB")
    W,H=a.size
    # full-image best offset
    best=None
    for dy in range(-2,3):
        for dx in range(-2,3):
            sh=ImageChops.offset(b,dx,dy)
            d=ImageChops.difference(a,sh).convert("L")
            c=sum(1 for v in d.get_flattened_data() if v>30)
            if best is None or c<best[0]: best=(c,dx,dy)
    print(f"{label}: full best offset dx={best[1]} dy={best[2]} (>30 count {best[0]})")
    # per-column diff concentration (no offset)
    d=ImageChops.difference(a,b).convert("L")
    px=d.get_flattened_data()
    col=[0]*W
    for i,v in enumerate(px):
        if v>30: col[i%W]+=1
    topcols=sorted(range(W),key=lambda x:-col[x])[:8]
    print("   top columns:", [(x,col[x]) for x in topcols])
