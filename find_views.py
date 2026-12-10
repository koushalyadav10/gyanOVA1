import re

with open('web/templates/index.html', 'r', encoding='utf-8') as f:
    lines = f.readlines()

for i, line in enumerate(lines):
    if 'style.display' in line and 'View' in line:
        print(f"L{i+1}: {line.strip()}")
