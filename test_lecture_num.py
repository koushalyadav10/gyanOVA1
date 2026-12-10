import re
import sqlite3

conn = sqlite3.connect("C:/Users/hp/.gemini/antigravity/scratch/telegram_course_downloader/data/courses.db")
conn.row_factory = sqlite3.Row
c = conn.cursor()
c.execute("SELECT message_id, resolved_filename, sequence_index FROM videos WHERE mime_type = 'video/mp4' LIMIT 30")
rows = c.fetchall()

def extract_lecture_num(fn, fallback_seq):
    m = re.findall(r'\b0*(\d+)\b', fn)
    if m:
        # If there are numbers, usually the last number before .mp4 is the lecture number
        # e.g., "03 - Algebra 03.mp4" -> "03"
        # "01 - Orientation Class By Aditya Ranjan Sir.mp4" -> "01"
        return int(m[-1])
    return fallback_seq

for r in rows:
    fn = r['resolved_filename']
    seq = extract_lecture_num(fn, r['sequence_index'])
    print(f"FN: '{fn}' -> Lecture Num: {seq} (was sequence_index: {r['sequence_index']})")
