import sys
sys.path.insert(0, r'C:\Users\hp\.gemini\antigravity\scratch\telegram_course_downloader')
from cloud.remote_exec import run_remote

out, err, code = run_remote("grep -i -n algebra /opt/prahaar_lms/utils/thumbnail_generator.py")
print("Remote thumbnail_generator algebra snippet:\n", out)
