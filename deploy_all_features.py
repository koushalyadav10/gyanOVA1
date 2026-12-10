import io
import tarfile
import base64
from pathlib import Path
from cloud.remote_exec import run_remote

print("1. Preparing tar archive in memory...")
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as tar:
    for rel_path in ["database/db_manager.py", "core/backup_worker.py", "core/vault_cloner.py", "web/server.py", "web/templates/index.html", "web/static/service-worker.js"]:
        local_p = Path(rel_path)
        data = local_p.read_bytes()
        ti = tarfile.TarInfo(name=rel_path)
        ti.size = len(data)
        ti.mtime = int(local_p.stat().st_mtime)
        ti.mode = 0o644
        tar.addfile(ti, io.BytesIO(data))

archive_bytes = buf.getvalue()
b64_str = base64.b64encode(archive_bytes).decode("ascii")
print(f"Archive compressed size: {len(archive_bytes)} bytes, base64 size: {len(b64_str)} bytes")

remote_script = f"""
cat << 'EOF' | base64 -d | tar -xzf - -C /opt/prahaar_lms/
{b64_str}
EOF

echo "Files extracted. Checking python compilation..."
python3 -m py_compile /opt/prahaar_lms/web/server.py /opt/prahaar_lms/database/db_manager.py

echo "Restarting service..."
sudo systemctl restart prahaar-lms
sleep 3
sudo systemctl is-active prahaar-lms
"""

print("2. Uploading and executing on Lightsail...")
out, err, code = run_remote("bash", script_input=remote_script)
print("STDOUT:\n", out)
if err:
    print("STDERR:\n", err)
print("Exit code:", code)
