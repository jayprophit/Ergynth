from PIL import Image
import numpy as np, os
base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
for src in ['capture','checks/round-0']:
    im=np.asarray(Image.open(os.path.join(base,src,'screenshot-390.png')).convert('L'))
    print(src)
    for y in range(560,900):
        row=im[y]
        # long horizontal dark run
        dark=row<120
        # longest consecutive run
        best=0;cur=0
        for v in dark:
            if v: cur+=1; best=max(best,cur)
            else: cur=0
        if best>200:
            xs=np.where(dark)[0]
            print(' y',y,'darkrun',best,'from',xs[0],'to',xs[-1])
