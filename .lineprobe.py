from PIL import Image
root = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
def probe(label,path,x,y0,y1):
    im=Image.open(root+path).convert("L")
    runs=[]; cur=None
    for y in range(y0,y1):
        v=im.getpixel((x,y))
        dark = v<200
        if dark and cur is None: cur=y
        elif not dark and cur is not None:
            runs.append((cur,y-1)); cur=None
    if cur is not None: runs.append((cur,y1-1))
    print(f"{label} x={x}: dark runs {runs[:12]}")

probe("about768 ours","\\checks\\round-0\\routes\\about\\screenshot-768.png",62,120,220)
probe("about768 orig","\\capture\\routes\\about\\screenshot-768.png",62,120,220)
probe("about768 ours x63","\\checks\\round-0\\routes\\about\\screenshot-768.png",63,120,220)
probe("about768 orig x63","\\capture\\routes\\about\\screenshot-768.png",63,120,220)
