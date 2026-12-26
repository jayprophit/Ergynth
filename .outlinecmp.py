import json, os
base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"
for name, sub in [('start',''),('privacy','routes/privacy'),('new','routes/new'),('terms','routes/terms'),('about','routes/about')]:
    a=json.load(open(os.path.join(base,'capture',sub,'capture.json'),encoding='utf-8'))
    b=json.load(open(os.path.join(base,'checks','round-0',sub,'capture.json'),encoding='utf-8'))
    print('='*60); print(name, 'outline lengths', len(a['outline']), len(b['outline']))
    for i,(x,y) in enumerate(zip(a['outline'],b['outline'])):
        diffs={k:(x.get(k),y.get(k)) for k in set(x)|set(y) if x.get(k)!=y.get(k)}
        if diffs:
            print(f"  [{i}] {x.get('tag')}.{x.get('class','')}", diffs)
