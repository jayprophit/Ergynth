from PIL import Image
import numpy as np

for path,label in [
 ('capture/routes/new/screenshot-768.png','ORIG /new768'),
 ('checks/round-0/routes/new/screenshot-768.png','MINE /new768'),
]:
    im = np.asarray(Image.open(path).convert('L'))
    col = im[:, 150:620]
    dark = (col < 80).sum(axis=1)
    runs=[]; start=None
    for y,v in enumerate(dark):
        if v>100 and start is None: start=y
        elif v<=100 and start is not None: runs.append((start,y-1)); start=None
    if start is not None: runs.append((start,len(dark)-1))
    print(label,'dark-row runs (>100 px dark in x150-620):',runs)
    # OR divider line: gray pixels around y 520-535
    for y in range(520,538):
        c=(im[y,140:630]<235).sum()
        if c>50: print('  line y',y,'count',c)
