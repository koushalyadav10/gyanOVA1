from cloud.remote_exec import run_remote

cmd = """python3 -c '
import sqlite3
from pathlib import Path

conn = sqlite3.connect("/opt/prahaar_lms/data/courses.db")
c = conn.cursor()
c.execute("SELECT message_id, original_filename, file_size FROM videos")
db_sizes = {r[0]: (r[1], r[2]) for r in c.fetchall()}

pdf_dir = Path("/opt/prahaar_lms/cache/pdfs")
for f in pdf_dir.glob("*.pdf"):
    try:
        msg_id = int(f.stem.split("_")[-1])
        fname, expected = db_sizes.get(msg_id, ("Unknown", 0))
        actual = f.stat().st_size
        valid = actual == expected
        print(f"Msg {msg_id}: actual={actual}, expected={expected}, match={valid}, file={fname}")
    except Exception as e:
        print("Error on", f.name, e)
' """

out, err, code = run_remote(cmd)
print(out)
if err:
    print("ERR:", err)
