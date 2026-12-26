from PIL import Image
import numpy as np

def load(p): return np.asarray(Image.open(p).convert('L')).astype(int)

def best_shift(a,b,y0,y1,x0,x1,maxs=4):
    A=a[y0:y1,x0:x1]
    best=None
    for s in range(-maxs,maxs+1):
        B=b[y0+s:y1+s, x0:x1]
        if B.shape!=A.shape: continue
        d=np.abs(A-B)
        score=(d>8).sum()
        if best is None or score<best[1]: best=(s,score)
    return best

for route,w,bands in [
 ('new',768,[(80,100),(300,470),(500,540),(545,615),(615,690),(790,920)]),
 ('new',390,[(80,100),(280,460),(480,560),(560,620),(620,700),(720,920)]),
 ('about',768,[(25,50),(100,200),(820,900)]),
]:
    a=load('capture/routes/%s/screenshot-%d.png'%(route,w))
    b=load('checks/round-0/routes/%s/screenshot-%d.png'%(route,w))
    print('====',route,w)
    for y0,y1 in bands:
        print('  band %d-%d: best shift %s'%(y0,y1,best_shift(a,b,y0,y1,0,w)))
