from PIL import Image
import numpy as np, os
base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
for w,x0,x1 in [(1440,960,1430),(768,280,760),(390,30,360)]:
    print('#### WIDTH',w)
    for src in ['capture','checks/round-0']:
        im=np.asarray(Image.open(os.path.join(base,src,f'screenshot-{w}.png')).convert('L'))
        ystart = 600 if w==1440 else (600 if w==768 else 580)
        region=im[ystart:900,x0:x1]<100
        rows=region.sum(axis=1)
        runs=[]; on=False
        for i,v in enumerate(rows):
            if v>3 and not on: s=i; on=True
            elif v<=3 and on:
                if i-s>=2: runs.append((ystart+s,ystart+i-1))
                on=False
        if on: runs.append((ystart+s,899))
        print(src, runs[:20])
