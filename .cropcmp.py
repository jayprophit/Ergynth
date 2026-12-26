from PIL import Image

def crop_pair(a, b, box, out, scale=2):
    ia = Image.open(a).convert('RGB').crop(box)
    ib = Image.open(b).convert('RGB').crop(box)
    ia = ia.resize((ia.width*scale, ia.height*scale))
    ib = ib.resize((ib.width*scale, ib.height*scale))
    w = max(ia.width, ib.width)
    h = ia.height + ib.height + 10
    canvas = Image.new('RGB', (w,h), (255,0,255))
    canvas.paste(ia,(0,0)); canvas.paste(ib,(0,ia.height+10))
    canvas.save(out)
    print(out, box)

crop_pair('capture/routes/new/screenshot-768.png','checks/round-0/routes/new/screenshot-768.png',
          (140,500,630,620), '.cmp-new768-btn.png')
crop_pair('capture/routes/new/screenshot-768.png','checks/round-0/routes/new/screenshot-768.png',
          (0,790,768,920), '.cmp-new768-foot.png')
