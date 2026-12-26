from PIL import Image
import numpy as np, os
base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
for w,x0,x1 in [(390,0,390),(1440,0,400)]:
    print('#### WIDTH',w)
    for src in ['capture','checks/round-0']:
        im=np.asarray(Image.open(os.path.join(base,src,f'screenshot-{w}.png')).convert('L'))
        reg=im[110:185,x0:x1]<100
        rows=reg.sum(axis=1)
        runs=[];on=False
        for i,v in enumerate(rows):
            if v>2 and not on: s=i;on=True
            elif v<=2 and on:
                if i-s>=2: runs.append((110+s,110+i-1,int(rows[s:i].sum())))
                on=False
        if on: runs.append((110+s,184))
        print(src,runs)
