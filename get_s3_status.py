import os
import boto3

session = boto3.Session(
    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID', ''),
    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY', ''),
    region_name='ap-south-1'
)
s3 = session.client('s3')
paginator = s3.get_paginator('list_objects_v2')

pdf_count = 0
vid_count = 0
vid_bytes = 0

for page in paginator.paginate(Bucket='prahaar-course-vault-324200381281'):
    for obj in page.get('Contents', []):
        k = obj['Key']
        sz = obj['Size']
        if k.endswith('.pdf'):
            pdf_count += 1
        elif k.endswith('.mp4'):
            vid_count += 1
            vid_bytes += sz

gb = vid_bytes / (1024 ** 3)
print(f"S3_STATUS: PDFs={pdf_count}, Videos={vid_count}, Video_GB={gb:.2f}")
