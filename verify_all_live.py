import urllib.request, json, time

def check(name, url, headers=None):
    if headers is None:
        headers = {}
    t0 = time.time()
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0', **headers})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read()
            print(f"✅ {name}: HTTP {r.status} in {time.time()-t0:.2f}s, size={len(data)}")
            return data
    except Exception as e:
        print(f"❌ {name}: {e}")
        return None

print("Testing live endpoints on http://3.108.194.250:8080 ...")
check("Auth Status", "http://3.108.194.250:8080/api/auth/status")
hist = check("History API", "http://3.108.194.250:8080/api/history")
if hist:
    items = json.loads(hist.decode('utf-8')).get('history', [])
    print(f"   -> Found {len(items)} synced history items on AWS:")
    for it in items[:5]:
        print(f"      * [{it.get('last_watched_at')}] {it.get('resolved_filename')} (watched {it.get('watch_count')}x, progress: {it.get('watch_progress_secs')}s)")

check("Stream 541 (Head Byte)", "http://3.108.194.250:8080/api/stream/541", {'Range': 'bytes=0-1024'})
check("PDF 542 (Head Byte)", "http://3.108.194.250:8080/api/pdf/542", {'Range': 'bytes=0-1024'})
check("PDF 542 (Full 8MB)", "http://3.108.194.250:8080/api/pdf/542")
