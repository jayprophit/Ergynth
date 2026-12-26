import os
import numpy as np
from PIL import Image

base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
regions = [
    ("privacy390", "routes/privacy", 390, 4240, 4460),
    ("terms390",   "routes/terms",   390, 2280, 2320),
    ("start390",   "",               390, 595,  735),
    ("about768",   "routes/about",   768, 200,  475),
    ("about390",   "routes/about",   390, 380,  400),
    ("new390",     "routes/new",     390, 300,  340),
    ("new768",     "routes/new",     768, 320,  480),
    ("start1440",  "",               1440, 570, 680),
]
for name, sub, w, y0, y1 in regions:
    a = np.asarray(Image.open(os.path.join(base, "capture", sub, f"screenshot-{w}.png")).convert("L")).astype(float)
    b = np.asarray(Image.open(os.path.join(base, "checks", "round-0", sub, f"screenshot-{w}.png")).convert("L")).astype(float)
    best = None
    for dy in range(-4, 5):
        for dx in range(-3, 4):
            aa = a[y0:y1, max(0,dx):w+min(0,dx)]
            bb = b[y0+dy:y1+dy, max(0,-dx):w+min(0,-dx)]
            if aa.shape != bb.shape: continue
            m = np.abs(aa-bb).mean()
            if best is None or m < best[0]: best = (m, dx, dy)
    cur = np.abs(a[y0:y1,:]-b[y0:y1,:]).mean()
    print(f"{name:11s} current={cur:6.2f} best={best[0]:6.2f} at dx={best[1]:+d} dy={best[2]:+d}")
