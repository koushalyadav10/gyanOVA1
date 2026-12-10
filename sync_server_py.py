from pathlib import Path
from cloud.remote_exec import run_remote

local_server = Path("web/server.py").read_text(encoding="utf-8")
script = f"""cat << 'EOF' > /opt/prahaar_lms/web/server.py
{local_server}
EOF
sudo systemctl restart prahaar-lms
sleep 3
sudo systemctl is-active prahaar-lms
"""
out, err, code = run_remote("bash", script_input=script)
print(out)
if err:
    print("Stderr:", err)
