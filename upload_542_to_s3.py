import os
from cloud.remote_exec import run_remote

cmd = """python3 -c '
import boto3
from pathlib import Path

target = Path("/opt/prahaar_lms/cache/pdfs/-1004454195218_542.pdf")
s3 = boto3.client("s3", aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID', ''), aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY', ''), region_name="ap-south-1")
bucket = "prahaar-course-vault-324200381281"

for key in ["media/542.pdf", "pdfs/-1004454195218_542.pdf"]:
    s3.upload_file(str(target), bucket, key, ExtraArgs={"ContentType": "application/pdf"})
    print("Uploaded complete file to S3:", key)
' """

out, err, code = run_remote(cmd)
print(out)
if err:
    print("ERR:", err)
