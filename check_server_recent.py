from cloud.remote_exec import run_remote

stdout, stderr, code = run_remote("journalctl -u prahaar-lms -n 25 --no-pager")
print(stdout)
