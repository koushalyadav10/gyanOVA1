import urllib.request
import urllib.parse
from PIL import Image
import io

BASE_URL = "http://3.108.194.250:8080"

print("--- 1. Testing Video Thumbnail (Msg 541 - Digital Sum 01) ---")
req = urllib.request.Request(f"{BASE_URL}/api/thumbnail/541", headers={"User-Agent": "Mozilla/5.0"})
with urllib.request.urlopen(req) as resp:
    data = resp.read()
    img = Image.open(io.BytesIO(data))
    print(f"Status: {resp.status}, Content-Type: {resp.headers.get('Content-Type')}, Size: {len(data)} bytes, Resolution: {img.size}")

print("\n--- 2. Testing PDF Thumbnail (Msg 542 - Digital Sum 01 PDF) ---")
req = urllib.request.Request(f"{BASE_URL}/api/thumbnail/542", headers={"User-Agent": "Mozilla/5.0"})
with urllib.request.urlopen(req) as resp:
    data = resp.read()
    img = Image.open(io.BytesIO(data))
    print(f"Status: {resp.status}, Content-Type: {resp.headers.get('Content-Type')}, Size: {len(data)} bytes, Resolution: {img.size}")

print("\n--- 3. Testing Video Thumbnail (Msg 548 - Digital Sum 02) ---")
req = urllib.request.Request(f"{BASE_URL}/api/thumbnail/548", headers={"User-Agent": "Mozilla/5.0"})
with urllib.request.urlopen(req) as resp:
    data = resp.read()
    img = Image.open(io.BytesIO(data))
    print(f"Status: {resp.status}, Content-Type: {resp.headers.get('Content-Type')}, Size: {len(data)} bytes, Resolution: {img.size}")

print("\n--- 4. Testing PDF Direct Download (Msg 542?download=true) ---")
class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

opener = urllib.request.build_opener(NoRedirectHandler)
try:
    resp = opener.open(f"{BASE_URL}/api/pdf/542?download=true")
    print(f"Status: {resp.status}, Location: {resp.headers.get('Location')}")
except urllib.error.HTTPError as e:
    print(f"HTTP {e.code}, Location: {e.headers.get('Location')}")
    # Inspect query params of S3 signed url
    loc = e.headers.get('Location', '')
    if loc:
        parsed = urllib.parse.urlparse(loc)
        qs = urllib.parse.parse_qs(parsed.query)
        print("S3 response-content-disposition:", qs.get('response-content-disposition'))

print("\n--- 5. Testing PDF Inline Viewer (Msg 542) ---")
try:
    resp = opener.open(f"{BASE_URL}/api/pdf/542")
    print(f"Status: {resp.status}, Location: {resp.headers.get('Location')}")
except urllib.error.HTTPError as e:
    print(f"HTTP {e.code}, Location: {e.headers.get('Location')}")
    loc = e.headers.get('Location', '')
    if loc:
        parsed = urllib.parse.urlparse(loc)
        qs = urllib.parse.parse_qs(parsed.query)
        print("S3 response-content-disposition:", qs.get('response-content-disposition'))
        print("S3 response-content-type:", qs.get('response-content-type'))
