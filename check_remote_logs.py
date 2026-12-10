import sys
from cloud.remote_exec import run_remote

cmd = 'journalctl -u prahaar-lms --since "1 hour ago" --no-pager | grep -iE "pdf|542|541|1251|error" | tail -n 50'
out, err, code = run_remote(cmd)
print("STDOUT:\n", out)
if err:
    print("STDERR:\n", err)
