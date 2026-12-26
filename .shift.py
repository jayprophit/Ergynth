from PIL import Image
import numpy as np, os
base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"

def bestshift(op,bp,box):
    a=np.asarray(Image.open(op).convert('RGB').crop(box)).astype(int)
    b=np.asarray(Image.open(bp).convert('RGB').crop(box)).astype(int)
    out=[]
    for dy in range(-3,4):
        for dx in range(-2,3):
            # shift b by dy,dx within box
            y0=max(0,dy); y1=min(a.shape[0],a.shape[0]+dy)
            x0=max(0,dx); x1=min(a.shape[1],a.shape[1]+dx)
            d=np.abs(a[y0:y1,x0:x1]-b[y0-dy:y1-dy,x0-dx:x1-dx]).mean()
            out.append((round(d,3),dy,dx))
    out.sort()
    return out[:5]

for src,sub in [('', ''),('routes/new','routes/new'),('routes/about','routes/about')]:
    for w in (1440,768,390):
        op=os.path.join(base,'capture',sub,f'screenshot-{w}.png')
        bp=os.path.join(base,'checks','round-0',sub,f'screenshot-{w}.png')
        H=Image.open(op).size[1]
        print(src or 'start',w,'footer',bestshift(op,bp,(0,H-80,w,H)))
