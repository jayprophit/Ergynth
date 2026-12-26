import sys
p = r'C:\Users\jpowe\AppData\Local\Temp\opencode\polsia-index.css'
s = open(p, encoding='utf-8', errors='replace').read()
for t in sys.argv[1:]:
    print('\n===== ' + t + ' =====')
    start = 0
    for n in range(12):
        i = s.find(t, start)
        if i < 0: break
        print(s[max(0, i-160):i+240].replace('\n', ' '))
        print('---')
        start = i + len(t)
