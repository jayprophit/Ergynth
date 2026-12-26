import sys
p = r'C:\Users\jpowe\AppData\Local\Temp\opencode\polsia-index.css'
s = open(p, encoding='utf-8', errors='replace').read()
terms = sys.argv[1:] or ['marketing-page-inner', 'marketing-content', 'marketing-back', 'marketing-meta']
for t in terms:
    print('\n===== ' + t + ' =====')
    start = 0
    n = 0
    while n < 8:
        i = s.find(t, start)
        if i < 0: break
        print(s[max(0, i-180):i+420].replace('\n', ' '))
        print('---')
        start = i + len(t)
        n += 1
