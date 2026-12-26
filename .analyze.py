import os
from PIL import Image, ImageChops
root = r"C:\Users\jpowe\Desktop\projects\polsia free v1"

def analyze(label, rp, w, y0=0, y1=None):
    if rp == "":
        a = Image.open(os.path.join(root, "checks", "round-0", f"screenshot-{w}.png")).convert("RGB")
        b = Image.open(os.path.join(root, "capture", f"screenshot-{w}.png")).convert("RGB")
    else:
        a = Image.open(os.path.join(root, "checks", "round-0", rp, f"screenshot-{w}.png")).convert("RGB")
        b = Image.open(os.path.join(root, "capture", rp, f"screenshot-{w}.png")).convert("RGB")
    W,H = a.size
    if y1 is None: y1 = min(H, 500)
    # find best alignment offset in [-3,3] using sampled region
    reg_a = a.crop((0,y0,W,min(y1,H)))
    reg_b = b.crop((0,y0,W,min(y1,H)))
    best=None
    for dy in range(-3,4):
        for dx in range(-3,4):
            shift = ImageChops.offset(reg_b, dx, dy)
            d = ImageChops.difference(reg_a, shift).convert("L")
            px=d.get_flattened_data()
            s=sum(1 for v in px if v>20)
            if best is None or s<best[0]: best=(s,dx,dy)
    print(f"{label}: best offset (dx,dy)={best[1:]} with >20 count {best[0]}")
    # sample colors where differing
    d = ImageChops.difference(reg_a, reg_b).convert("L")
    pa=list(reg_a.get_flattened_data()); pb=list(reg_b.get_flattened_data()); pd=list(d.get_flattened_data())
    cnt=0; suma=[0,0,0]; sumb=[0,0,0]
    for va,vb,vd in zip(pa,pb,pd):
        if vd>20:
            cnt+=1
            for i in range(3): suma[i]+=va[i]; sumb[i]+=vb[i]
    if cnt:
        print("   avg ours:", [round(x/cnt,1) for x in suma], " avg orig:", [round(x/cnt,1) for x in sumb])

analyze("privacy390", "routes/privacy", 390)
analyze("terms390", "routes/terms", 390)
analyze("start768", "", 768)
