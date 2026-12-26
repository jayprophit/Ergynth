from PIL import Image
import numpy as np, os
base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
for src in ['capture','checks/round-0']:
    im=np.asarray(Image.open(os.path.join(base,src,'screenshot-390.png')).convert('L'))
    print('===',src)
    region=im[580:890,30:360]<100
    rows=region.sum(axis=1)
    runs=[]; on=False
    for i,v in enumerate(rows):
        if v>3 and not on: s=i; on=True
        elif v<=3 and on: 
            if i-s>=2: runs.append((580+s,580+i-1,int(rows[s:i].sum())))
            on=False
    if on: runs.append((580+s,889,int(rows[s:].sum())))
    print(runs)
