# PRAHAAR 4.0 — Deployment & Operations Guide

## 1. Production Environment
- **Server:** AWS Lightsail Ubuntu (`3.108.194.250`, `913 MiB` RAM + `2.0 GiB` Swap).
- **Reverse Proxy:** Nginx (`:80` / `:443` HTTP/2, Let's Encrypt TLS for `3-108-194-250.sslip.io`) → `http://127.0.0.1:8080`.
- **Service:** `prahaar-lms.service` running `/usr/bin/python3 /usr/local/bin/uvicorn web.server:app --host 0.0.0.0 --port 8080`.
- **Environment File:** `/opt/prahaar_lms/.env` (`chmod 600`) containing `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION`, `AWS_S3_VAULT_BUCKET`, and `PRAHAAR_AUTH_SECRET` (plus optional `PRAHAAR_OWNER_MOBILE` / `PRAHAAR_OWNER_PASSWORD`).

## 2. Initial Owner Credentials Retrieval
On first startup without `PRAHAAR_OWNER_PASSWORD` set, `ensure_owner_account()` creates `OWNER-01` and writes one-time bootstrap credentials to `/opt/prahaar_lms/data/.owner_bootstrap` (`chmod 600`). Log in at `https://3-108-194-250.sslip.io/login` and immediately rotate the password or set `PRAHAAR_OWNER_MOBILE` / `PRAHAAR_OWNER_PASSWORD`.

## 3. Safe Deployment Procedure
1. Backup DB: `sudo /usr/bin/python3 -c "import sqlite3; s=sqlite3.connect('/opt/prahaar_lms/data/courses.db'); d=sqlite3.connect('/opt/prahaar_lms/data/courses.db.bak'); s.backup(d)"`
2. Install dependencies: `sudo pip3 install -r /opt/prahaar_lms/requirements.txt`
3. Restart service: `sudo systemctl restart prahaar-lms`
4. Verify: `sudo systemctl is-active prahaar-lms` and `curl -I https://3-108-194-250.sslip.io/login`
