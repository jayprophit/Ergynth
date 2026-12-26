from PIL import Image, ImageChops, ImageEnhance
base = r'C:\Users\jpowe\Desktop\projects\polsia free v1'
pairs = [
 ('start-390', base+r'\capture\screenshot-390.png', base+r'\checks\round-0\screenshot-390.png'),
 ('new-390', base+r'\capture\routes\new\screenshot-390.png', base+r'\checks\round-0\routes\new\screenshot-390.png'),
 ('privacy-390', base+r'\capture\routes\privacy\screenshot-390.png', base+r'\checks\round-0\routes\privacy\screenshot-390.png'),
 ('terms-768', base+r'\capture\routes\terms\screenshot-768.png', base+r'\checks\round-0\routes\terms\screenshot-768.png'),
]
for name, a, b in pairs:
    try:
        ia = Image.open(a).convert('RGB'); ib = Image.open(b).convert('RGB')
    except Exception as e:
        print(name, 'ERR', e); continue
    print(name, ia.size, ib.size)
    if ia.size != ib.size: continue
    diff = ImageChops.difference(ia, ib)
    gray = diff.convert('L')
    w,h = gray.size
    rows = []
    for y in range(h):
        cnt = sum(1 for x in range(w) if gray.getpixel((x,y)) > 40)
        if cnt: rows.append((cnt,y))
    rows.sort(reverse=True)
    print(' top rows:', rows[:15])
    out = r'C:\Users\jpowe\AppData\Local\Temp\opencode\diff-'+name+'.png'
    ImageEnhance.Contrast(diff).enhance(3).save(out)
    print(' saved', out)
