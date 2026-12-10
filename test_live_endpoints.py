import urllib.request

urls = [
    'http://3.108.194.250:8080/api/thumbnail/557',  # 01 - Algebra 01.mp4
    'http://3.108.194.250:8080/api/thumbnail/564',  # 02 - Algebra 02.mp4
    'http://3.108.194.250:8080/api/thumbnail/565',  # 02 - Algebra 02 PDF.pdf
    'http://3.108.194.250:8080/api/thumbnail/1251'  # 01 - Figure Counting 01 PDF.pdf
]

for url in urls:
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            content = resp.read()
            print(f"{url} -> Status {resp.status}, Content-Type: {resp.headers.get('Content-Type')}, Size: {len(content)} bytes")
    except Exception as e:
        print(f"{url} -> Error: {e}")
