from PIL import Image
import numpy as np, os
base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"

def score(a,b,dy):
    # shift b relative to a by dy (b at y-dy compared to a at y); return mean abs diff
    h=a.shape[0]
    y0=max(0,dy); y1=min(h,h+dy)
    return np.abs(a[y0:y1]-b[y0-dy:y1-dy]).mean()

for name,sub in [('start',''),('privacy','routes/privacy'),('new','routes/new'),('terms','routes/terms'),('about','routes/about')]:
    for w in (1440,768,390):
        a=np.asarray(Image.open(os.path.join(base,'capture',sub,f'screenshot-{w}.png')).convert('L')).astype(float)
        b=np.asarray(Image.open(os.path.join(base,'checks','round-0',sub,f'screenshot-{w}.png')).convert('L')).astype(float)
        best=sorted([(score(a,b,dy),dy) for dy in range(-3,4)])[:3]
        # bands
        H=a.shape[0]
        bands=[('top',0,min(200,H)),('mid',min(200,H),min(600,H)),('banner',min(580,H),min(900,H)),('bottom',max(0,H-120),H)]
        bs={}
        for bn,y0,y1 in bands:
            if y1>y0:
                aa=a[y0:y1]; bb=b[y0:y1]
                bs[bn]=min([(score(aa,bb,dy),dy) for dy in range(-3,4)])
        print(f"{name:8s} {w:4d} full {[(round(s,2),d) for s,d in best]} bands {[(k,round(s,2),d) for k,(s,d) in bs.items()]}")
