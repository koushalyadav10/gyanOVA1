import urllib.request

urls = [
    'http://3.108.194.250:8080/api/thumbnail/541',   # Digital Sum
    'http://3.108.194.250:8080/api/thumbnail/2952',  # Profit And Loss
    'http://3.108.194.250:8080/api/thumbnail/2519',  # Quadratic Equation
    'http://3.108.194.250:8080/api/thumbnail/994',   # Calculation Videos
]

for url in urls:
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            content = resp.read()
            print(f"{url} -> Status {resp.status}, Content-Type: {resp.headers.get('Content-Type')}, Size: {len(content)} bytes")
    except Exception as e:
        print(f"{url} -> Error: {e}")
