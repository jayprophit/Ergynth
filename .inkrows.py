import os, sys
import numpy as np
from PIL import Image
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"

def bands(img, x0, x1, y0, y1, thresh=120):
    g = np.asarray(img.convert("L"))[y0:y1, x0:x1]
    ink = (g < thresh).sum(axis=1)
    out=[]; s=None
    for i,v in enumerate(ink):
        if v>2:
            if s is None: s=i
            last=i
        else:
            if s is not None:
                out.append((y0+s,y0+last)); s=None
    if s is not None: out.append((y0+s,y0+last))
    return out

for name, sub, w, region in [
    ("start390","",390,(16,374,580,890)),
    ("new390","routes/new",390,(16,374,580,760)),
    ("privacy390","routes/privacy",390,(16,374,4240,4460)),
    ("about768","routes/about",768,(80,700,200,475)),
]:
    x0,x1,y0,y1=region
    a=Image.open(os.path.join(base,"capture",sub,f"screenshot-{w}.png"))
    b=Image.open(os.path.join(base,"checks","round-0",sub,f"screenshot-{w}.png"))
    ba=bands(a,x0,x1,y0,y1); bb=bands(b,x0,x1,y0,y1)
    print("==",name)
    print("  orig:",ba)
    print("  build:",bb)
