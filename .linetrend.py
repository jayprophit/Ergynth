import os, json
import numpy as np
from PIL import Image

base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"

for name, sub, w, y0, y1, step in [
    ("privacy390", "routes/privacy", 390, 4240, 4620, 17),
    ("terms390",   "routes/terms",   390, 2280, 2320, 16),
    ("start390",   "",               390, 595,  735, 17),
    ("about768",   "routes/about",   768, 200,  475, 18),
]:
    a = np.asarray(Image.open(os.path.join(base, "capture", sub, f"screenshot-{w}.png")).convert("L")).astype(float)
    b = np.asarray(Image.open(os.path.join(base, "checks", "round-0", sub, f"screenshot-{w}.png")).convert("L")).astype(float)
    print("==", name)
    for y in range(y0, y1 - step, step):
        best = None
        for dy in range(-5, 6):
            aa = a[y:y+step, :]; bb = b[y+dy:y+dy+step, :]
            if aa.shape != bb.shape: continue
            m = np.abs(aa-bb).mean()
            if best is None or m < best[0]: best = (m, dy)
        print(f"  y={y:5d} bestdy={best[1]:+d} residual={best[0]:5.2f}")

print("\n=== DESIGN TOKENS ===")
for name, sub in [("start",""),("privacy","routes/privacy"),("new","routes/new"),("about","routes/about"),("terms","routes/terms")]:
    for folder in ("capture","checks/round-0"):
        d = json.load(open(os.path.join(base, folder, sub, "capture.json"), encoding="utf-8"))
        ds = d.get("design", {})
        print(name, folder, "font_sizes=", ds.get("font_sizes"), "line_heights=", ds.get("line_heights"), "font_weights=", ds.get("font_weights"))
