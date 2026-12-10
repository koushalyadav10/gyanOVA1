from cloud.remote_exec import run_remote

out, err, code = run_remote("journalctl -u prahaar-lms --no-pager -n 20")
print("=== RECENT LOGS ===")
print(out)
