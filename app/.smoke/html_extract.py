import sys
p = r'C:\Users\jpowe\Desktop\projects\polsia free v1\checks\original-privacy\page.html'
s = open(p, encoding='utf-8', errors='replace').read()
i = s.find('marketing-page-inner')
print(s[i-100:i+1800])
