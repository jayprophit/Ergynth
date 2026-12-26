from PIL import Image
root='C:/Users/jpowe/Desktop/projects/polsia free v1/'
def holes(path,x0,x1,y0,y1):
    im=Image.open(root+path).convert('L')
    runs=[];cur=None
    for y in range(y0,y1):
        dark=any(im.getpixel((x,y))<200 for x in range(x0,x1))
        if dark and cur is None: cur=y
        elif not dark and cur is not None:
            runs.append((cur,y-1));cur=None
    if cur: runs.append((cur,y1-1))
    return runs
for n,p in [('ours','checks/round-0/routes/about/screenshot-390.png'),('orig','capture/routes/about/screenshot-390.png')]:
    print(n, holes(p,17,31,110,1700)[:20])
