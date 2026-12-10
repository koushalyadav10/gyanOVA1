with open('patch_full_features.py', 'r', encoding='utf-8') as f:
    text = f.read()

with open('web/templates/index.html', 'r', encoding='utf-8') as f:
    html = f.read()

import re
markers = re.findall(r'(\b\w+_(?:target|marker)\b)\s*=\s*"""([\s\S]*?)"""', text)
print(f"Total markers: {len(markers)}")
for name, val in markers:
    print(f"{name}: {'FOUND' if val in html else 'NOT FOUND'}")
