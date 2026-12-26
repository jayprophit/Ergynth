import json, os
base = os.path.dirname(os.path.abspath(__file__))
for route in ['privacy','new','terms','about']:
    o = json.load(open(os.path.join(base,'capture','routes',route,'capture.json'), encoding='utf-8'))
    m = json.load(open(os.path.join(base,'checks','round-0','routes',route,'capture.json'), encoding='utf-8'))
    print('#'*72)
    print('ROUTE /'+route)
    for i in range(len(o['layouts'])):
        ol = o['layouts'][i]; ml = m['layouts'][i]
        diffs = []
        if ol['page_h'] != ml['page_h']: diffs.append("page_h O=%s M=%s" % (ol['page_h'], ml['page_h']))
        if ol['type'] != ml['type']: diffs.append("type O=%s M=%s" % (ol['type'], ml['type']))
        ob = {b['tag']: b for b in ol['blocks']}; mb = {b['tag']: b for b in ml['blocks']}
        blocks = []
        for tag in ob:
            a = ob[tag]; b = mb.get(tag, {})
            bd = []
            for k in a:
                if a[k] != b.get(k): bd.append("%s: O=%s M=%s" % (k, a[k], b.get(k)))
            if bd: blocks.append('[%s] %s' % (tag, ', '.join(bd)))
        if set(ob) != set(mb): blocks.append('TAGSET %s' % str(set(ob) ^ set(mb)))
        print("  W%s h=%s/%s: %s" % (
            ol['width'], ol['page_h'], ml['page_h'],
            'OK' if not blocks and not diffs else ' | '.join(diffs+blocks)))
