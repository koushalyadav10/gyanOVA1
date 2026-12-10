import os
import boto3

session = boto3.Session(
    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID', ''),
    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY', ''),
    region_name='ap-south-1'
)
lightsail = session.client('lightsail')
instances = lightsail.get_instances()
for inst in instances.get('instances', []):
    name = inst['name']
    ip = inst['publicIpAddress']
    ports = inst.get('networking', {}).get('ports', [])
    print(f"Instance: {name}, IP: {ip}")
    for p in ports:
        print(f"  Port: {p.get('fromPort')}-{p.get('toPort')} ({p.get('protocol')})")
