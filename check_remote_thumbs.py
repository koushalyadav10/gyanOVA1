from cloud.remote_exec import run_remote

cmd = """python3 -c "
from pathlib import Path
p = Path('/opt/prahaar_lms/cache/thumbs')
print('Total files in thumbs:', len(list(p.glob('*'))))
for f in list(p.glob('*'))[:20]:
    print(f.name, f.stat().st_size)
" """

out, err, code = run_remote(cmd)
print("STDOUT:\n", out)
if err:
    print("STDERR:\n", err)
