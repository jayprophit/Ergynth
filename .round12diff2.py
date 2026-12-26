import os
from PIL import Image, ImageChops

root = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
cases = [
    ("privacy390", "routes/privacy", 390),
    ("terms390", "routes/terms", 390),
    ("start768", "", 768),
    ("about390", "routes/about", 390),
    ("new390", "routes/new", 390),
]

for label, rp, w in cases:
    if rp == "":
        a_path = os.path.join(root, "checks", "round-0", f"screenshot-{w}.png")
        b_path = os.path.join(root, "capture", f"screenshot-{w}.png")
    else:
        a_path = os.path.join(root, "checks", "round-0", rp, f"screenshot-{w}.png")
        b_path = os.path.join(root, "capture", rp, f"screenshot-{w}.png")
    a = Image.open(a_path).convert("RGB")
    b = Image.open(b_path).convert("RGB")
    W, H = a.size
    d = ImageChops.difference(a, b).convert("L")
    # per-band counts (band=100px)
    band = 100
    bands = []
    for y in range(0, H, band):
        crop = d.crop((0, y, W, min(y+band, H)))
        px = crop.get_flattened_data()
        c = sum(1 for v in px if v > 20)
        bands.append((y, c))
    total = sum(c for _, c in bands)
    print(f"=== {label} total>20={total} ({total/(W*H)*100:.2f}%) ===")
    top = sorted(bands, key=lambda x: -x[1])[:12]
    for y, c in top:
        print(f"  band y={y:5d}-{y+band}: {c}")
    # save amplified diff image (only top region around worst band)
    diff_img = ImageChops.difference(a, b)
    diff_img = diff_img.point(lambda v: min(255, v*3))
    diff_img.save(os.path.join(root, f".diff-{label}.png"))
    # worst-band crop of ours & orig
    worst = top[0][0]
    y0 = max(0, worst-40); y1 = min(H, worst+140)
    a.crop((0, y0, W, y1)).save(os.path.join(root, f".crop-{label}-ours.png"))
    b.crop((0, y0, W, y1)).save(os.path.join(root, f".crop-{label}-orig.png"))
