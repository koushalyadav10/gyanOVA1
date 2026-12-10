from cloud.remote_exec import run_remote

out, err, code = run_remote("cat /opt/prahaar_lms/web/templates/index.html")
with open("web/templates/index.html", "w", encoding="utf-8") as f:
    f.write(out)
print("Restored web/templates/index.html cleanly from Lightsail, size:", len(out))
