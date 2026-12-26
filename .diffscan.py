import os, sys
from PIL import Image, ImageChops

base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
pairs = [
    ("start", "", ""),
    ("privacy", "routes/privacy", "routes/privacy"),
    ("new", "routes/new", "routes/new"),
    ("terms", "routes/terms", "routes/terms"),
    ("about", "routes/about", "routes/about"),
]
for name, od, bd in pairs:
    for w in (1440, 768, 390):
        op = os.path.join(base, "capture", od, f"screenshot-{w}.png")
        bp = os.path.join(base, "checks", "round-0", bd, f"screenshot-{w}.png")
        a = Image.open(op).convert("RGB")
        b = Image.open(bp).convert("RGB")
        if a.size != b.size:
            print(name, w, "SIZE", a.size, b.size); continue
        d = ImageChops.difference(a, b)
        # count pixels above thresholds
        import numpy as np
        an = np.asarray(a).astype(int); bn = np.asarray(b).astype(int)
        diff = np.abs(an - bn).max(axis=2)
        h, wd = diff.shape
        print(f"{name:8s} {w:4d} meanabs={diff.mean():5.2f} gt8={(diff>8).sum()/diff.size*100:5.2f}% gt24={(diff>24).sum()/diff.size*100:5.2f}%")
        # row bands of significant difference (gt16)
        gt = diff > 16
        rows = gt.sum(axis=1)
        band = 0
        bands = []
        for y in range(h):
            if rows[y] > gt.shape[1]*0.02:
                if band == 0: start = y
                band = 1
                last = y
            else:
                if band:
                    if last - start >= 1: bands.append((start, last, int(rows[start:last+1].sum())))
                    band = 0
        if band and last-start>=1: bands.append((start,last,int(rows[start:last+1].sum())))
        bands.sort(key=lambda x:-x[2])
        print("   worst row bands:", bands[:12])
