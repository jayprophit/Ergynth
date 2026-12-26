import os
from PIL import Image, ImageChops
root = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
cases = [
 ("about768","routes/about",768,(40,120,100,300)),
 ("about390","routes/about",390,(10,120,60,300)),
 ("privacy390","routes/privacy",390,(30,250,100,420)),
]
for label,rp,w,box in cases:
    if rp=="":
        a=Image.open(os.path.join(root,"checks","round-0",f"screenshot-{w}.png")).convert("RGB")
        b=Image.open(os.path.join(root,"capture",f"screenshot-{w}.png")).convert("RGB")
    else:
        a=Image.open(os.path.join(root,"checks","round-0",rp,f"screenshot-{w}.png")).convert("RGB")
        b=Image.open(os.path.join(root,"capture",rp,f"screenshot-{w}.png")).convert("RGB")
    ca=a.crop(box); cb=b.crop(box)
    ca.resize((ca.width*5, ca.height*5), Image.Resampling.NEAREST).save(os.path.join(root,f".z-{label}-ours.png"))
    cb.resize((cb.width*5, cb.height*5), Image.Resampling.NEAREST).save(os.path.join(root,f".z-{label}-orig.png"))
    d=ImageChops.difference(ca,cb).point(lambda v:min(255,v*4))
    d.resize((d.width*5,d.height*5),Image.Resampling.NEAREST).save(os.path.join(root,f".z-{label}-diff.png"))
