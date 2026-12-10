from pathlib import Path
from cloud.remote_exec import run_remote

scanner = Path("core/channel_scanner.py").read_text(encoding="utf-8")
server = Path("web/server.py").read_text(encoding="utf-8")

script = f"""cat << 'EOF' > /opt/prahaar_lms/core/channel_scanner.py
{scanner}
EOF

cat << 'EOF' > /opt/prahaar_lms/web/server.py
{server}
EOF

sudo systemctl restart prahaar-lms
sleep 3
sudo systemctl is-active prahaar-lms
"""

out, err, code = run_remote("bash", script_input=script)
print(out)
if err:
    print("Stderr:", err)
