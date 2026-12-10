import urllib.request
import ssl

ctx = ssl.create_default_context()
test_ids = [541, 548, 838, 2519, 542]

for mid in test_ids:
    url = f"https://3-108-194-250.sslip.io/api/thumbnail/{mid}"
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, context=ctx, timeout=10) as resp:
        data = resp.read()
        out_path = f"C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/thumb_{mid}.jpg"
        with open(out_path, "wb") as f:
            f.write(data)
        print(f"Saved thumb_{mid}.jpg: {len(data)} bytes")
