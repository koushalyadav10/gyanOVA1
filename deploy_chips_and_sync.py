import time
from pathlib import Path
from cloud.remote_exec import run_remote

print("1. Reading local files...")
html_content = Path("web/templates/index.html").read_text(encoding="utf-8")
server_content = Path("web/server.py").read_text(encoding="utf-8")
print(f"HTML size: {len(html_content)} bytes")
print(f"Server size: {len(server_content)} bytes")

print("2. Uploading web/templates/index.html to Lightsail...")
out, err, code = run_remote("cat > /tmp/index.html && sudo mv /tmp/index.html /opt/prahaar_lms/web/templates/index.html && sudo chown ubuntu:ubuntu /opt/prahaar_lms/web/templates/index.html", script_input=html_content)
if code != 0:
    print(f"Failed to upload index.html: {err}")
    exit(1)
print("Uploaded index.html successfully.")

print("3. Uploading web/server.py to Lightsail...")
out, err, code = run_remote("cat > /tmp/server.py && sudo mv /tmp/server.py /opt/prahaar_lms/web/server.py && sudo chown ubuntu:ubuntu /opt/prahaar_lms/web/server.py", script_input=server_content)
if code != 0:
    print(f"Failed to upload server.py: {err}")
    exit(1)
print("Uploaded server.py successfully.")

print("4. Restarting prahaar-lms systemd service...")
out, err, code = run_remote("sudo systemctl restart prahaar-lms && sleep 3 && sudo systemctl is-active prahaar-lms")
print(f"Service status: {out.strip()}")

print("5. Verifying /api/sync/timeline endpoint...")
out, err, code = run_remote("curl -s http://localhost:8080/api/sync/timeline | head -c 300")
print(f"Timeline response: {out}")

print("6. Verifying .yt-chips-bar CSS top value in deployed index.html...")
out, err, code = run_remote("grep -n -C 3 'CATEGORY PILLS BAR' /opt/prahaar_lms/web/templates/index.html")
print(f"Chips bar CSS:\n{out}")

print("Deployment and verification complete!")
