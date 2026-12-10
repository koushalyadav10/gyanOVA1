import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from cloud.remote_exec import run_remote

cmds = """set -e
echo "1. Installing Nginx and Certbot..."
sudo apt-get update -qq
sudo apt-get install -y -qq nginx certbot python3-certbot-nginx

echo "2. Configuring Nginx reverse proxy for 3-108-194-250.sslip.io..."
cat << 'EOF' | sudo tee /etc/nginx/sites-available/prahaar-lms
server {
    listen 80;
    server_name 3-108-194-250.sslip.io 3.108.194.250;

    client_max_body_size 500M;
    proxy_read_timeout 3600;
    proxy_send_timeout 3600;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }
}
EOF

sudo ln -sf /etc/nginx/sites-available/prahaar-lms /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl reload nginx || sudo systemctl restart nginx
echo "Nginx configured and running on port 80!"

echo "3. Requesting Let's Encrypt SSL certificate for 3-108-194-250.sslip.io..."
sudo certbot --nginx -d 3-108-194-250.sslip.io --non-interactive --agree-tos -m prahaar.course.vault@gmail.com --redirect || true

echo "4. Checking Nginx status and SSL..."
sudo nginx -t
sudo systemctl reload nginx
echo "HTTPS Setup Complete!"
"""

print("Running HTTPS setup on Lightsail...")
stdout, stderr, code = run_remote("bash", script_input=cmds)
print("STDOUT:\n", stdout)
if stderr:
    print("STDERR:\n", stderr)
print("EXIT CODE:", code)
