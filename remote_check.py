from cloud.remote_exec import run_remote

out, err, code = run_remote("journalctl -u prahaar-lms -n 25 --no-pager")
print("Journalctl logs with error traceback:")
print(out)
