from PIL import Image
root='C:/Users/jpowe/Desktop/projects/polsia free v1/'
def rail(path,y0=160,y1=260):
    im=Image.open(root+path).convert('L'); W,H=im.size
    out=[]
    for x in range(W):
        c=sum(1 for y in range(y0,min(y1,H)) if im.getpixel((x,y))<200)
        if c>=10: out.append((x,c))
    return out
for w in [1440,768,390]:
    for n,p in [('ours',f'checks/round-0/routes/about/screenshot-{w}.png'),('orig',f'capture/routes/about/screenshot-{w}.png')]:
        print(w,n,rail(p)[:10])
