from cloud.remote_exec import run_remote

cmd = """python3 -c "
import sys
sys.path.insert(0, '/opt/prahaar_lms')
from core.stream_engine import StreamEngine
from database.db_manager import DatabaseManager
from core.telegram_client import telegram_auth

DEFAULT_CHANNEL_ID = -1004454195218
db = DatabaseManager('/opt/prahaar_lms/data/courses.db')
engine = StreamEngine(telegram_auth, db)

rec = engine.get_video_record(DEFAULT_CHANNEL_ID, 541)
print('Rec 541:', rec)

try:
    gen, status, headers = engine.prepare_stream_response(DEFAULT_CHANNEL_ID, 541, 'bytes=0-1000')
    print('Status:', status)
    print('Headers:', headers)
    first_chunk = next(gen)
    print('First chunk len:', len(first_chunk))
except Exception as e:
    import traceback
    traceback.print_exc()
" """

out, err, code = run_remote(cmd)
print("STDOUT:\n", out)
if err:
    print("STDERR:\n", err)


