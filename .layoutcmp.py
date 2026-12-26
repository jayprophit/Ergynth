import json, os
base = r"C:\Users\jpowe\Desktop\projects\polsia free v1"

for name, sub in [('start',''),('privacy','routes/privacy'),('new','routes/new'),('terms','routes/terms'),('about','routes/about')]:
    a=json.load(open(os.path.join(base,'capture',sub,'capture.json'),encoding='utf-8'))
    b=json.load(open(os.path.join(base,'checks','round-0',sub,'capture.json'),encoding='utf-8'))
    print('='*70); print(name)
    for ai,bi in zip(a['layouts'],b['layouts']):
        w=ai.get('w')
        print(' WIDTH',w,'keys a',sorted(ai.keys()))
        ab=ai.get('blocks',[]); bb=bi.get('blocks',[])
        print('  blocks',len(ab),len(bb))
        for x,y in zip(ab,bb):
            # compare common keys
            diffs={k:(x.get(k),y.get(k)) for k in set(x)|set(y) if x.get(k)!=y.get(k)}
            if diffs: print('   ',x.get('tag'),x.get('class',''),diffs)
        for k in set(ai)|set(bi):
            if k in ('blocks',): continue
            if ai.get(k)!=bi.get(k): print('  other',k,'A=',ai.get(k),'B=',bi.get(k))
    # design diffs
    for k in a['design']:
        if a['design'][k]!=b['design'].get(k):
            print('  DESIGN',k,'A=',a['design'][k],'B=',b['design'].get(k))
