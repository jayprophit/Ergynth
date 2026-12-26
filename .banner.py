from PIL import Image
root='C:/Users/jpowe/Desktop/projects/polsia free v1/'
def edges(n,p):
    im=Image.open(root+p).convert('RGB')
    W,H=im.size
    # find dark border pixels near expected banner region
    for x in [16,17,373,374]:
        dark=[y for y in range(560,900) if sum(im.getpixel((x,y)))<400]
        print(n,'x',x,'dark y range', (min(dark),max(dark)) if dark else None)
    # horizontal scan at y=577-581
    for y in [576,577,578,579,580,881,882,883,884,885]:
        dark=[x for x in range(0,W) if sum(im.getpixel((x,y)))<400]
        print(n,'y',y,'dark x range',(min(dark),max(dark)) if dark else None)

for n,p in [('ours','checks/round-0/screenshot-390.png'),('orig','capture/screenshot-390.png')]:
    print('====',n); edges(n,p)
