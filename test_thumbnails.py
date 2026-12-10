import urllib.request
import ssl

ctx = ssl.create_default_context()
test_ids = [541, 548, 838, 2519, 542] # Digital sum 1, 2, Algebra 4, Quadratic 1, PDF 542

for mid in test_ids:
    url = f"https://3-108-194-250.sslip.io/api/thumbnail/{mid}"
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, context=ctx, timeout=10) as resp:
            content = resp.read()
            ct = resp.headers.get('Content-Type')
            print(f"ID {mid}: Status {resp.status}, Content-Type: {ct}, Size: {len(content)} bytes")
    except Exception as e:
        print(f"ID {mid}: Failed -> {e}")
