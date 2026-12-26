from PIL import Image
import numpy as np

for path,label in [
 ('capture/routes/new/screenshot-390.png','ORIG'),
 ('checks/round-0/routes/new/screenshot-390.png','MINE'),
]:
    im = np.asarray(Image.open(path).convert('L'))
    sub = im[578:880, 40:355]
    dark = (sub < 120).sum(axis=1)
    runs=[]; start=None
    for i,v in enumerate(dark):
        if v>2 and start is None: start=i
        elif v<=2 and start is not None: runs.append((start+578,i-1+578)); start=None
    if start is not None: runs.append((start+578,len(dark)-1+578))
    print(label,'text row runs inside banner:',runs)
    print(label,'first 12 dark counts:',[(y+578,int(dark[y])) for y in range(0,40) if dark[y]>2])
