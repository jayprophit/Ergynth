import sys
from PIL import Image, ImageChops

def diff(a, b, label):
    ima = Image.open(a).convert('RGB')
    imb = Image.open(b).convert('RGB')
    if ima.size != imb.size:
        print(label, 'SIZE DIFF', ima.size, imb.size)
        imb = imb.resize(ima.size)
    d = ImageChops.difference(ima, imb)
    bbox = d.getbbox()
    if bbox is None:
        print(label, 'IDENTICAL')
        return
    import numpy as np
    arr = np.asarray(d).max(axis=2)
    ys, xs = np.where(arr > 8)
    if len(xs) == 0:
        print(label, 'no big diffs (bbox', bbox, ')')
        return
    print('%s: %d px differ >8, bbox=%s, y-range %d..%d, x-range %d..%d, maxdiff=%d' % (
        label, len(xs), bbox, ys.min(), ys.max(), xs.min(), xs.max(), arr.max()))
    # row histogram of differing pixels
    rows = {}
    for y in ys:
        rows[y] = rows.get(y, 0) + 1
    top = sorted(rows.items(), key=lambda kv: -kv[1])[:15]
    print('   busiest rows (y:count):', top)

pairs = [
 ('capture/routes/new/screenshot-768.png', 'checks/round-0/routes/new/screenshot-768.png', '/new 768'),
 ('capture/routes/new/screenshot-390.png', 'checks/round-0/routes/new/screenshot-390.png', '/new 390'),
 ('capture/routes/about/screenshot-768.png', 'checks/round-0/routes/about/screenshot-768.png', '/about 768'),
 ('capture/routes/about/screenshot-390.png', 'checks/round-0/routes/about/screenshot-390.png', '/about 390'),
 ('capture/routes/privacy/screenshot-390.png', 'checks/round-0/routes/privacy/screenshot-390.png', '/privacy 390'),
 ('capture/screenshot-1440.png', 'checks/round-0/screenshot-1440.png', 'start 1440'),
 ('capture/screenshot-768.png', 'checks/round-0/screenshot-768.png', 'start 768'),
 ('capture/screenshot-390.png', 'checks/round-0/screenshot-390.png', 'start 390'),
]
for a, b, l in pairs:
    diff(a, b, l)
