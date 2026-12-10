import urllib.request
import ssl

ctx = ssl.create_default_context()
for mid in [749, 838]:
    url = f"https://3-108-194-250.sslip.io/api/thumbnail/{mid}?v=5"
    with urllib.request.urlopen(url, context=ctx) as r:
        data = r.read()
        with open(f"C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/check_{mid}.jpg", "wb") as f:
            f.write(data)
        print(f"Downloaded check_{mid}.jpg: {len(data)} bytes")
