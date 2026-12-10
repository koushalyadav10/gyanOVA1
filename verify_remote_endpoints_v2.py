from cloud.remote_exec import run_remote

test_script = """
echo "=== 1. Checking Channels List ==="
curl -s http://127.0.0.1:8080/api/channels/list | jq .

echo "=== 2. Checking Analytics Summary ==="
curl -s http://127.0.0.1:8080/api/analytics/summary | jq .

echo "=== 3. Testing Study Pass Creation ==="
PASS_RES=$(curl -s -X POST http://127.0.0.1:8080/api/study_pass/create \
  -H "Content-Type: application/json" \
  -d '{"label": "Test Friend Pass", "duration_hours": 24}')
echo "$PASS_RES" | jq .
TOKEN=$(echo "$PASS_RES" | jq -r .token)

echo "=== 4. Verifying Study Pass Token ==="
curl -s "http://127.0.0.1:8080/api/study_pass/verify/$TOKEN" | jq .

echo "=== 5. Checking Background S3 Backup Worker Status ==="
python3 -c "
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
cur = conn.cursor()
cur.execute('SELECT s3_status, count(*) FROM videos GROUP BY s3_status')
print('Videos S3 Status:', cur.fetchall())
cur.execute('SELECT s3_status, count(*) FROM pdfs GROUP BY s3_status')
print('PDFs S3 Status:', cur.fetchall())
cur.execute('SELECT COUNT(*) FROM videos WHERE s3_status = \"failed\"')
print('Failed videos:', cur.fetchone()[0])
cur.execute('SELECT COUNT(*) FROM pdfs WHERE s3_status = \"failed\"')
print('Failed pdfs:', cur.fetchone()[0])
cur.execute('SELECT id, file_name, s3_key, updated_at FROM videos WHERE s3_status = \"completed\" ORDER BY updated_at DESC LIMIT 5')
print('Latest 5 backed up videos:')
for r in cur.fetchall():
    print(' ', r)
"

echo "=== 6. Checking LMS Service Logs ==="
journalctl -u prahaar-lms --no-pager -n 25
"""

out, err, code = run_remote("bash", script_input=test_script)
print("STDOUT:\n", out)
if err:
    print("STDERR:\n", err)
