from PIL import Image
import numpy as np

for path,label in [
 ('capture/routes/new/screenshot-390.png','ORIG /new390'),
 ('checks/round-0/routes/new/screenshot-390.png','MINE /new390'),
]:
    im = np.asarray(Image.open(path).convert('RGB')).astype(int)
    # find banner: white box with dark border, around y 570-890
    # detect dark border rows/cols
    g = im.mean(axis=2)
    # rows with long horizontal dark line (>200 px dark) in lower half
    for y in range(560,900):
        c = (g[y] < 120).sum()
        if c > 200:
            print(label,'dark hline y',y,'count',c)
    # columns with vertical dark line
    for x in range(0,390):
        c = (g[560:900,x] < 120).sum()
        if c > 200:
            print(label,'dark vline x',x,'count',c)
