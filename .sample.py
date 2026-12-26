from PIL import Image
from collections import Counter
import os, sys
base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"

def top_colors(path, box, n=12):
    im = Image.open(path).convert('RGB').crop(box)
    c = Counter(im.getdata())
    return c.most_common(n)

for src in ['capture', 'checks/round-0']:
    p = os.path.join(base, src, 'screenshot-1440.png')
    print(src, 'footer text box', top_colors(p, (40,860,300,885), 10))

# compare pixel rows around 867-877 for exact diff pattern
a = Image.open(os.path.join(base,'capture','screenshot-1440.png')).convert('RGB')
b = Image.open(os.path.join(base,'checks','round-0','screenshot-1440.png')).convert('RGB')
for y in [842,843,867,868,870,872,875,877,878]:
    # find first x where differ in 40..300
    xs=[x for x in range(40,300) if a.getpixel((x,y))!=b.getpixel((x,y))]
    if xs:
        x=xs[0]
        print('y',y,'first diff x',x,'orig',a.getpixel((x,y)),'build',b.getpixel((x,y)),'count',len(xs))
