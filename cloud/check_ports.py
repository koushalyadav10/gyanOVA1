import sys
from pathlib import Path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from cloud.remote_exec import run_remote

out, err, code = run_remote("sudo netstat -tlpn || sudo ss -tlpn")
print("Listening ports:\n", out)
