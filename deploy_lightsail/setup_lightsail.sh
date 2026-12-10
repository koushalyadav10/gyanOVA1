#!/bin/bash
# ==============================================================================
# AWS Lightsail 1-Click Deployment Script for PrahaarTube Streaming LMS
# ==============================================================================
set -e

echo "🚀 Starting AWS Lightsail Automated Setup for PrahaarTube LMS..."

# Update system packages
sudo apt-get update && sudo apt-get upgrade -y
sudo apt-get install -y curl git ufw sqlite3 ca-certificates

# Install Docker if not installed
if ! command -v docker &> /dev/null; then
    echo "📦 Installing Docker Engine..."
    curl -fsSL https://get.docker.com -o get-docker.sh
    sudo sh get-docker.sh
    sudo usermod -aG docker $USER
    sudo rm get-docker.sh
fi

# Install docker-compose
if ! command -v docker-compose &> /dev/null; then
    echo "📦 Installing Docker Compose..."
    sudo apt-get install -y docker-compose
fi

# Configure Firewall
echo "🔒 Configuring UFW Firewall (allowing 80, 443, 22)..."
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw --force enable

# Navigate to project deploy folder
cd "$(dirname "$0")"

echo "🔨 Building and launching PrahaarTube LMS Docker Container..."
docker-compose -f docker-compose.yml up -d --build

echo "=============================================================================="
echo "🎉 DEPLOYMENT COMPLETE! PrahaarTube LMS is LIVE 24/7 on AWS Lightsail!"
echo "🌐 Open your Lightsail Public IP in any browser: http://$(curl -s http://checkip.amazonaws.com)"
echo "=============================================================================="
