from PIL import Image
import numpy as np
for path,label in [
 ('capture/routes/new/screenshot-768.png','ORIG'),
 ('checks/round-0/routes/new/screenshot-768.png','MINE'),
]:
    im=np.asarray(Image.open(path).convert('L'))
    print('====',label)
    for y in range(300,580):
        row=im[y,140:630]
        nw=(row<245).sum()
        if nw>0:
            pass
    # print runs where non-white pixel count>5
    counts=[(y,(im[y,140:630]<245).sum()) for y in range(300,580)]
    runs=[]; s=None
    for y,c in counts:
        if c>5 and s is None: s=y
        elif c<=5 and s is not None: runs.append((s,y-1)); s=None
    if s: runs.append((s,579))
    print(' runs:',runs)
    for y in [527,526,575,573,572,574,441,442,443,444,445,446,447,448,449,450]:
        print('  y%d count %d min %d'%(y,(im[y,140:630]<245).sum(),im[y,140:630].min()))
