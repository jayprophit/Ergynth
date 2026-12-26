import os
from PIL import Image, ImageChops

root = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
pairs = [
    ("start", "", ""),
    ("privacy", "privacy", "routes/privacy"),
    ("new", "new", "routes/new"),
    ("terms", "terms", "routes/terms"),
    ("about", "about", "routes/about"),
]
widths = [1440, 768, 390]

def boxes(diff, thresh):
    # diff is grayscale 'L'
    mask = diff.point(lambda v: 255 if v > thresh else 0)
    bbox = mask.getbbox()
    return bbox

for name, cp, rp in pairs:
    for w in widths:
        if cp == "":
            a_path = os.path.join(root, "checks", "round-0", f"screenshot-{w}.png")
            b_path = os.path.join(root, "capture", f"screenshot-{w}.png")
        else:
            a_path = os.path.join(root, "checks", "round-0", rp, f"screenshot-{w}.png")
            b_path = os.path.join(root, "capture", rp, f"screenshot-{w}.png")
        a = Image.open(a_path).convert("RGB")
        b = Image.open(b_path).convert("RGB")
        if a.size != b.size:
            print(f"{name:8s} {w}: SIZE MISMATCH ours={a.size} orig={b.size}")
            continue
        d = ImageChops.difference(a, b).convert("L")
        px = list(d.getdata())
        n = len(px)
        c8 = sum(1 for v in px if v > 8)
        c20 = sum(1 for v in px if v > 20)
        c60 = sum(1 for v in px if v > 60)
        bb = boxes(d, 8)
        print(f"{name:8s} {w}: >8={c8/n*100:.2f}%  >20={c20/n*100:.2f}%  >60={c60/n*100:.2f}%  bbox8={bb}")
