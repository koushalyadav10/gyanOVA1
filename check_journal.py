from cloud.remote_exec import run_remote

out, err, code = run_remote("journalctl -u prahaar-lms --no-pager -n 35")
print("=== PRAHAAR-LMS JOURNAL LOGS ===")
print(out)
if err:
    print("Stderr:", err)
