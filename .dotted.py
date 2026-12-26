from PIL import Image
import os
root = r"C:\Users\jpowe\Desktop\projects\polsia free v1"

def line_x(path, y0=150, y1=350, thresh=200):
    im=Image.open(root+path).convert("L")
    W,H=im.size
    best=[]
    for x in range(0,min(W,120)):
        cnt=0
        for y in range(y0,min(y1,H)):
            if im.getpixel((x,y))<thresh: cnt+=1
        if cnt>30: best.append((x,cnt))
    return best

cases=[("start","",[1440,768,390]),("privacy","routes/privacy",[1440,768,390]),
       ("new","routes/new",[1440,768,390]),("terms","routes/terms",[1440,768,390]),
       ("about","routes/about",[1440,768,390])]
for name,rp,ws in cases:
    for w in ws:
        if rp=="":
            a=f"\\checks\\round-0\\screenshot-{w}.png"; b=f"\\capture\\screenshot-{w}.png"
        else:
            a=f"\\checks\\round-0\\{rp}\\screenshot-{w}.png"; b=f"\\capture\\{rp}\\screenshot-{w}.png"
        la=line_x(a); lb=line_x(b)
        print(f"{name:8s} {w}: ours={la}  orig={lb}")
