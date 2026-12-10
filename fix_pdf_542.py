from cloud.remote_exec import run_remote

cmd = """python3 -c '
from pathlib import Path
p = Path("/opt/prahaar_lms/cache/pdfs/-1004454195218_542.pdf")
if p.exists():
    p.unlink()
    print("Deleted truncated 542.pdf")
else:
    print("542.pdf does not exist")
' """

out, err, code = run_remote(cmd)
print(out)
