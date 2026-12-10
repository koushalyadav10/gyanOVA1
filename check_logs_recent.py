from cloud.remote_exec import run_remote

cmd = """python3 -c "
import glob, os
logs = glob.glob('/opt/prahaar_lms/logs/*.log')
for lf in logs:
    print('--- LOG:', lf)
    with open(lf, 'r', errors='ignore') as f:
        lines = f.readlines()
        print(''.join(lines[-40:]))
"
"""
stdout, stderr, code = run_remote(cmd)
print("Remote Logs:\n", stdout)
if stderr:
    print("Stderr:\n", stderr)
