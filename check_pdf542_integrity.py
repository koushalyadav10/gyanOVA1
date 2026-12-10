from cloud.remote_exec import run_remote

cmd = """python3 -c "
from pathlib import Path
p = Path('/opt/prahaar_lms/cache/pdfs/-1004454195218_542.pdf')
print('Exists:', p.exists(), 'Size:', p.stat().st_size if p.exists() else 0)
if p.exists():
    data = p.read_bytes()
    print('Start:', data[:30])
    print('End:', data[-50:])
" """

out, err, code = run_remote(cmd)
print(out)
if err:
    print("ERR:", err)
