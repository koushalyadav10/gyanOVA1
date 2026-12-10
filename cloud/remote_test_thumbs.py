import sys
from pathlib import Path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from cloud.remote_exec import run_remote

script = """
python3 -c "
import sys
sys.path.insert(0, '/opt/prahaar_lms')
from database.db_manager import DatabaseManager
from utils.thumbnail_generator import ensure_thumbnail_for_item
db = DatabaseManager('/opt/prahaar_lms/data/courses.db')
v = db.get_video_by_message_id(-1004454195218, 2675)
print('Record 2675:', v.resolved_filename, v.chapter, v.sequence_index)
p = ensure_thumbnail_for_item(v.to_dict())
print('Generated path:', p, 'exists:', p.exists(), 'size:', p.stat().st_size if p.exists() else 0)
"
"""

stdout, stderr, code = run_remote("bash", script_input=script)
print("STDOUT:\n", stdout)
if stderr:
    print("STDERR:\n", stderr)
