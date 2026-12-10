import os
import boto3

session = boto3.Session(
    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID', ''),
    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY', ''),
    region_name='ap-south-1'
)
lightsail = session.client('lightsail')
res = lightsail.open_instance_public_ports(
    instanceName='prahaar-lms-server',
    portInfo={'fromPort': 443, 'toPort': 443, 'protocol': 'tcp'}
)
print("Open port 443 result:", res.get('operation', {}).get('status'))
