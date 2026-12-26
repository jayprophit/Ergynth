import os
from PIL import Image
base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
for name, sub, w, y0, y1 in [("start390","",390,755,900),("new390","routes/new",390,775,900),("about390","routes/about",390,1640,1786)]:
    a = Image.open(os.path.join(base,"capture",sub,f"screenshot-{w}.png")).convert("RGB").crop((0,y0,w,y1))
    b = Image.open(os.path.join(base,"checks","round-0",sub,f"screenshot-{w}.png")).convert("RGB").crop((0,y0,w,y1))
    h=y1-y0
    out=Image.new("RGB",(w*2,h),"white"); out.paste(a,(0,0)); out.paste(b,(w,0))
    out=out.resize((w*4,h*2))
    out.save(os.path.join(base,f".foot-{name}.png")); print(name, out.size)
