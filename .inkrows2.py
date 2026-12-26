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
            if s is not None: out.append((y0+s,y0+last)); s=None
    if s is not None: out.append((y0+s,y0+last))
    return out

for name, sub, w, region in [
    ("privacy390-top","routes/privacy",390,(16,374,180,520)),
    ("privacy390-h2","routes/privacy",390,(16,374,800,1000)),
    ("terms390-top","routes/terms",390,(16,374,180,520)),
]:
    x0,x1,y0,y1=region
    a=Image.open(os.path.join(base,"capture",sub,f"screenshot-{w}.png"))
    b=Image.open(os.path.join(base,"checks","round-0",sub,f"screenshot-{w}.png"))
    print("==",name)
    print("  orig:",bands(a,x0,x1,y0,y1))
    print("  build:",bands(b,x0,x1,y0,y1))
