import sys
from pathlib import Path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from cloud.remote_exec import run_remote

out, err, code = run_remote("which cloudflared || echo not_found")
print("cloudflared:", out.strip())

out2, err2, code2 = run_remote("which nginx || echo not_found")
print("nginx:", out2.strip())

out3, err3, code3 = run_remote("curl -s https://api.ipify.org")
print("public ip:", out3.strip())
