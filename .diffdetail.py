import os
from PIL import Image, ImageChops
root='C:/Users/jpowe/Desktop/projects/polsia free v1/'
cases=[
 ('start768','',768,(0,280,768,620)),
 ('new768','routes/new',768,(0,280,768,620)),
 ('new390','routes/new',390,(0,280,390,620)),
 ('privacy390','routes/privacy',390,(0,250,390,420)),
]
for label,rp,w,box in cases:
 if rp=='': a=Image.open(root+f'checks/round-0/screenshot-{w}.png').convert('RGB'); b=Image.open(root+f'capture/screenshot-{w}.png').convert('RGB')
 else: a=Image.open(root+f'checks/round-0/{rp}/screenshot-{w}.png').convert('RGB'); b=Image.open(root+f'capture/{rp}/screenshot-{w}.png').convert('RGB')
 ca=a.crop(box); cb=b.crop(box)
 d=ImageChops.difference(ca,cb).point(lambda v:min(255,v*4))
 d.save(root+f'.dd-{label}-diff.png')
 ca.save(root+f'.dd-{label}-ours.png'); cb.save(root+f'.dd-{label}-orig.png')
 # best offset in this crop
 best=None
 for dy in range(-2,3):
  for dx in range(-2,3):
   sh=ImageChops.offset(cb,dx,dy)
   dd=ImageChops.difference(ca,sh).convert('L')
   c=sum(1 for v in dd.get_flattened_data() if v>30)
   if best is None or c<best[0]: best=(c,dx,dy)
 print(label,'best offset dx,dy=',best[1:],'count',best[0])
