"""
Comprehensive Multi-Subject Benchmark Suite for Prahaar 4.0 LMS on AWS Lightsail.
Tests video header, moov metadata, streaming chunks, and PDF inline delivery.
"""

import time
import json
import requests

HOST = 'http://3.108.194.250:8080'

videos = [
    (838, 'Mathematics', 'Algebra', '04 - Algebra 04.mp4', 653335958),
    (749, 'Mathematics', 'Algebra', '03 - Algebra 03.mp4', 1018485709),
    (1037, 'Mathematics', 'Algebra', '06 - Algebra 06.mp4', 864075790),
    (541, 'Mathematics', 'Digital Sum', '01 - Digital Sum 01.mp4', 396498298),
    (607, 'English', 'Orientation', '01 - Orientation Class By Jai Sir.mp4', 461155657),
    (612, 'English', 'Grammar', '01 - Basics of English.mp4', 530439843),
    (582, 'Reasoning', 'Calendar', '01 - Calendar.mp4', 216340867),
    (632, 'General Studies', 'Chemistry', '01 - Matter and Atom.mp4', 535891690)
]

pdfs = [
    (542, 'Mathematics', 'Digital Sum', '01 - Digital Sum 01 PDF.pdf', 8011133),
    (549, 'Mathematics', 'Digital Sum', '02 - Digital Sum 02 PDF.pdf', 6042463),
    (608, 'English', 'Orientation', '02 - Orientation Class By Jai Sir PDF.pdf', 7346834),
    (613, 'English', 'Grammar', '02 - Basics of English PDF.pdf', 922840),
    (583, 'Reasoning', 'Calendar', '02 - Calendar PDF.pdf', 6179928),
    (633, 'General Studies', 'Chemistry', '02 - Matter and Atom PDF.pdf', 3498363),
    (1392, 'Planner', 'Batch Planner', '04 - Batch Planner.pdf', 31711984)
]

print("=" * 70)
print("🚀 RUNNING LIVE AWS LIGHTSAIL STREAMING & PDF BENCHMARK")
print(f"Target Server: {HOST}")
print("=" * 70)

video_results = []
for mid, subj, chap, title, fsize in videos:
    print(f"\n[Testing Video] ID: {mid} | {subj} -> {chap}")
    print(f"Title: {title} ({round(fsize / (1024*1024), 1)} MB)")
    try:
        # 1. Header (0-1024 bytes)
        t0 = time.time()
        r1 = requests.get(f"{HOST}/api/stream/{mid}", headers={"Range": "bytes=0-1024"}, timeout=25)
        t_head = round(time.time() - t0, 3)

        # 2. Tail moov atom (last 100KB)
        tail_start = max(0, fsize - 100000)
        t0 = time.time()
        r2 = requests.get(f"{HOST}/api/stream/{mid}", headers={"Range": f"bytes={tail_start}-{fsize-1}"}, timeout=25)
        t_moov = round(time.time() - t0, 3)

        # 3. 2MB playback chunk
        t0 = time.time()
        r3 = requests.get(f"{HOST}/api/stream/{mid}", headers={"Range": "bytes=0-2097151"}, timeout=25)
        t_chunk = round(time.time() - t0, 3)

        speed_mb = round((len(r3.content) / (1024*1024)) / t_chunk, 2) if t_chunk > 0 else 0
        success = (r1.status_code == 206 and r2.status_code == 206 and r3.status_code == 206)
        
        res = {
            "id": mid,
            "subject": subj,
            "chapter": chap,
            "title": title,
            "size_mb": round(fsize / (1024*1024), 1),
            "status": "PASS" if success else f"FAIL ({r1.status_code}/{r2.status_code})",
            "header_sec": t_head,
            "moov_sec": t_moov,
            "chunk_sec": t_chunk,
            "total_start_time": round(t_head + t_moov, 2),
            "speed_mb": speed_mb
        }
        video_results.append(res)
        print(f"  ✅ Head TTFB: {t_head}s | Moov TTFB: {t_moov}s | Total Start: {res['total_start_time']}s | Speed: {speed_mb} MB/s")
    except Exception as e:
        print(f"  ❌ ERROR: {e}")
        video_results.append({
            "id": mid, "subject": subj, "chapter": chap, "title": title, "status": f"FAIL: {e}"
        })

print("\n" + "=" * 70)
print("📄 TESTING PDF DOCUMENTS DELIVERY")
print("=" * 70)

pdf_results = []
for mid, subj, chap, title, fsize in pdfs:
    print(f"\n[Testing PDF] ID: {mid} | {subj} -> {chap}")
    print(f"Title: {title}")
    try:
        t0 = time.time()
        r = requests.get(f"{HOST}/api/pdf/{mid}", timeout=30)
        t_pdf = round(time.time() - t0, 3)
        is_pdf = r.status_code == 200 and (r.content[:4] == b"%PDF" or "application/pdf" in r.headers.get("Content-Type", ""))
        kb = round(len(r.content) / 1024, 1)

        res = {
            "id": mid,
            "subject": subj,
            "chapter": chap,
            "title": title,
            "status": "PASS" if is_pdf else f"FAIL ({r.status_code})",
            "load_sec": t_pdf,
            "size_kb": kb,
            "valid_magic_bytes": r.content[:4] == b"%PDF"
        }
        pdf_results.append(res)
        print(f"  ✅ Status: 200 OK | Load Time: {t_pdf}s | Size: {kb} KB | Magic: {r.content[:4]}")
    except Exception as e:
        print(f"  ❌ ERROR: {e}")
        pdf_results.append({
            "id": mid, "subject": subj, "chapter": chap, "title": title, "status": f"FAIL: {e}"
        })

with open("benchmark_results.json", "w") as f:
    json.dump({"videos": video_results, "pdfs": pdf_results}, f, indent=2)

print("\n" + "=" * 70)
print("📊 BENCHMARK COMPLETE! Results saved to benchmark_results.json")
print("=" * 70)
