#!/bin/bash
# ═══════════════════════════════════════════════════════════════
#  VelTon VPN — Deploy Bot to Server
#  Run from your LOCAL machine (where the project is)
#  Usage: bash deploy_bot.sh user@your-server-ip
# ═══════════════════════════════════════════════════════════════

set -e

if [ -z "$1" ]; then
    echo "Usage: bash deploy_bot.sh user@server-ip"
    echo "Example: bash deploy_bot.sh root@your-server-ip"
    exit 1
fi

SERVER=${1:-"root@your-server-ip"}
PORT=${2:-48192}
BOT_DIR="/opt/velton-bot"
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

echo "📦 Deploying VelTon Bot to ${SERVER} on port ${PORT}..."

# Upload project files via tar archive
echo "📤 Uploading files..."
ssh -p $PORT $SERVER "mkdir -p ${BOT_DIR}/logs"

tar -czf /tmp/velton_update.tar.gz \
    --exclude='__pycache__' --exclude='*.pyc' --exclude='.env' \
    --exclude='venv' --exclude='velton.db' --exclude='logs' \
    -C "${PROJECT_DIR}" bot web requirements.txt run_web.py

scp -P $PORT /tmp/velton_update.tar.gz "${SERVER}:${BOT_DIR}/velton_update.tar.gz"
rm -f /tmp/velton_update.tar.gz

# Install dependencies and restart
echo "📦 Updating on server..."
ssh -p $PORT $SERVER "cd ${BOT_DIR} && tar -xzf velton_update.tar.gz && rm -f velton_update.tar.gz && if [ -d 'venv' ]; then ./venv/bin/pip install -r requirements.txt; fi && systemctl restart velton-bot"

# Restart bot service
echo "🔄 Restarting bot..."
ssh $SERVER "systemctl restart velton-bot"

# Check status
echo "📊 Checking status..."
ssh $SERVER "systemctl status velton-bot --no-pager" || true

echo ""
echo "✅ Deploy complete!"
echo "📋 Logs: ssh ${SERVER} journalctl -u velton-bot -f"
