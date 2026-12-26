import sys
from PIL import Image, ImageChops, ImageEnhance

def heat(a, b, out, label):
    ima = Image.open(a).convert('RGB')
    imb = Image.open(b).convert('RGB')
    if ima.size != imb.size:
        imb = imb.crop((0,0,ima.size[0],ima.size[1]))
    d = ImageChops.difference(ima, imb)
    d = ImageEnhance.Contrast(d).enhance(4)
    d = ImageEnhance.Brightness(d).enhance(3)
    d.save(out)
    print(label, '->', out)

pairs = [
 ('capture/routes/new/screenshot-768.png', 'checks/round-0/routes/new/screenshot-768.png', '.heat-new768.png','new768'),
 ('capture/routes/new/screenshot-390.png', 'checks/round-0/routes/new/screenshot-390.png', '.heat-new390.png','new390'),
 ('capture/routes/about/screenshot-768.png', 'checks/round-0/routes/about/screenshot-768.png', '.heat-about768.png','about768'),
 ('capture/routes/about/screenshot-390.png', 'checks/round-0/routes/about/screenshot-390.png', '.heat-about390.png','about390'),
]
for a,b,o,l in pairs: heat(a,b,o,l)
