from pathlib import Path
from cloud.remote_exec import run_remote

local_worker = Path("core/backup_worker.py").read_text(encoding="utf-8")
script = f"""cat << 'EOF' > /opt/prahaar_lms/core/backup_worker.py
{local_worker}
EOF
echo "Updated backup_worker.py on Lightsail!"
"""
out, err, code = run_remote("bash", script_input=script)
print(out)
if err:
    print("Stderr:", err)
