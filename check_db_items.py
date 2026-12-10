import sqlite3

conn = sqlite3.connect("C:/Users/hp/.gemini/antigravity/scratch/telegram_course_downloader/data/courses.db")
conn.row_factory = sqlite3.Row
cursor = conn.cursor()

cursor.execute("SELECT message_id, sequence_index, subject, chapter, resolved_filename, mime_type, file_size FROM videos WHERE chapter LIKE '%Quadratic%' OR chapter LIKE '%Algebra%' ORDER BY chapter, sequence_index LIMIT 25")
rows = cursor.fetchall()
for r in rows:
    print(dict(r))
