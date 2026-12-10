import os
import boto3, subprocess

session = boto3.Session(aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID', ''), aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY', ''), region_name='ap-south-1')
ls = session.client('lightsail')
details = ls.get_instance_access_details(instanceName='prahaar-lms-server')['accessDetails']
with open('cloud/lightsail_key.pem', 'w') as f:
    f.write(details['privateKey'])
with open('cloud/lightsail_key.pem-cert.pub', 'w') as f:
    f.write(details['certKey'])

remote_script = """
from telethon import TelegramClient
import asyncio
c = TelegramClient('/opt/prahaar_lms/sessions/telegram_downloader_user', 37091455, '0516bf4306498af3f20fcd8663ce8ef7')
async def t():
    try:
        await c.connect()
        auth = await c.is_user_authorized()
        print('AWS_AUTHORIZED:', auth)
        if auth:
            me = await c.get_me()
            print('AWS_ME:', me.first_name, me.phone)
        await c.disconnect()
    except Exception as e:
        print('AWS_ERROR:', e)
asyncio.run(t())
"""

ssh_cmd = [
    'ssh', '-i', 'cloud/lightsail_key.pem',
    '-o', 'CertificateFile=cloud/lightsail_key.pem-cert.pub',
    '-o', 'StrictHostKeyChecking=no',
    'ubuntu@3.108.194.250',
    f"python3 -c \"{remote_script}\""
]

res = subprocess.run(ssh_cmd, capture_output=True, text=True)
print("STDOUT:", res.stdout)
print("STDERR:", res.stderr)
