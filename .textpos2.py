from PIL import Image
root = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
def leftmost(path,y0,y1,x0=80,x1=300,thr=180):
    im=Image.open(root+path).convert("L")
    xs=[]
    for x in range(x0,x1):
        for y in range(y0,y1):
            if im.getpixel((x,y))<thr: xs.append(x); break
    return xs[:12]

for label,a,b in [
 ("about768","\\checks\\round-0\\routes\\about\\screenshot-768.png","\\capture\\routes\\about\\screenshot-768.png"),
 ("about390","\\checks\\round-0\\routes\\about\\screenshot-390.png","\\capture\\routes\\about\\screenshot-390.png"),
]:
    for band in [(172,187),(205,220),(280,300),(930,950)]:
        print(label,band,"ours",leftmost(a,*band),"orig",leftmost(b,*band))
