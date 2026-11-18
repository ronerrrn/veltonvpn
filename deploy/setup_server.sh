#!/bin/bash
# ═══════════════════════════════════════════════════════════════
#  VelTon VPN — Full Server Setup Script
#  Run on fresh Ubuntu 22.04/24.04 VPS
#  Usage: sudo bash setup_server.sh
# ═══════════════════════════════════════════════════════════════

set -e

# ── Colors ───────────────────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

echo -e "${BLUE}"
echo "╔═══════════════════════════════════════════╗"
echo "║     VelTon VPN — Server Setup Script      ║"
echo "╚═══════════════════════════════════════════╝"
echo -e "${NC}"

# ── Variables ────────────────────────────────────────────────
read -p "Введи домен для сервера (или нажми Enter для IP): " DOMAIN
read -p "Введи пароль для Marzban админа: " MARZBAN_PASS
read -p "Введи токен Telegram бота: " BOT_TOKEN
read -p "Введи твой Telegram ID (для админки): " ADMIN_ID

MARZBAN_USER="admin"
SERVER_IP=$(curl -s ifconfig.me)

echo -e "\n${YELLOW}Server IP: ${SERVER_IP}${NC}"
echo -e "${YELLOW}Domain: ${DOMAIN:-$SERVER_IP}${NC}\n"

# ═══════════════════════════════════════════════════════════════
#  1. SYSTEM UPDATE
# ═══════════════════════════════════════════════════════════════
echo -e "${GREEN}[1/6] Обновление системы...${NC}"
apt update && apt upgrade -y
apt install -y curl wget git ufw software-properties-common \
    python3 python3-pip python3-venv

# ═══════════════════════════════════════════════════════════════
#  2. FIREWALL
# ═══════════════════════════════════════════════════════════════
echo -e "${GREEN}[2/6] Настройка файрвола...${NC}"
ufw allow 22/tcp    # SSH
ufw allow 80/tcp    # HTTP (for certs)
ufw allow 443/tcp   # HTTPS
ufw allow 8443/tcp  # Marzban panel
ufw allow 2053/tcp  # VLESS
ufw allow 2083/tcp  # VMess
ufw allow 2087/tcp  # Trojan
ufw --force enable

# ═══════════════════════════════════════════════════════════════
#  3. INSTALL DOCKER
# ═══════════════════════════════════════════════════════════════
echo -e "${GREEN}[3/6] Установка Docker...${NC}"
if ! command -v docker &> /dev/null; then
    curl -fsSL https://get.docker.com | sh
    systemctl enable docker
    systemctl start docker
fi
echo -e "Docker version: $(docker --version)"

# ═══════════════════════════════════════════════════════════════
#  4. INSTALL MARZBAN
# ═══════════════════════════════════════════════════════════════
echo -e "${GREEN}[4/6] Установка Marzban...${NC}"

# Official install script
if [ ! -d "/opt/marzban" ]; then
    bash -c "$(curl -sL https://github.com/Gozargah/Marzban-scripts/raw/master/marzban.sh)" @ install
fi

# Wait for Marzban to start
echo "Ожидание запуска Marzban..."
sleep 10

# Create admin user
docker exec marzban marzban-cli admin create \
    --username "${MARZBAN_USER}" \
    --password "${MARZBAN_PASS}" 2>/dev/null || true

echo -e "${GREEN}✅ Marzban установлен${NC}"
echo -e "   Панель: https://${SERVER_IP}:8443/dashboard"
echo -e "   Логин: ${MARZBAN_USER}"

# ── Configure Marzban xray ───────────────────────────────────
echo -e "${GREEN}Настройка Xray конфигурации...${NC}"

# Backup default config
cp /opt/marzban/xray_config.json /opt/marzban/xray_config.json.bak 2>/dev/null || true

# Write optimized xray config with VLESS Reality + VMess + Trojan
cat > /opt/marzban/xray_config.json << 'XRAY_EOF'
{
  "log": {
    "loglevel": "warning"
  },
  "inbounds": [
    {
      "tag": "VLESS TCP REALITY",
      "listen": "0.0.0.0",
      "port": 2053,
      "protocol": "vless",
      "settings": {
        "clients": [],
        "decryption": "none"
      },
      "streamSettings": {
        "network": "tcp",
        "tcpSettings": {},
        "security": "reality",
        "realitySettings": {
          "show": false,
          "dest": "www.google.com:443",
          "xver": 0,
          "serverNames": [
            "www.google.com",
            "google.com"
          ],
          "privateKey": "",
          "shortIds": [
            "",
            "0123456789abcdef"
          ]
        }
      },
      "sniffing": {
        "enabled": true,
        "destOverride": [
          "http",
          "tls",
          "quic"
        ]
      }
    },
    {
      "tag": "VMess TCP",
      "listen": "0.0.0.0",
      "port": 2083,
      "protocol": "vmess",
      "settings": {
        "clients": []
      },
      "streamSettings": {
        "network": "tcp",
        "security": "none"
      },
      "sniffing": {
        "enabled": true,
        "destOverride": [
          "http",
          "tls"
        ]
      }
    },
    {
      "tag": "Trojan TCP",
      "listen": "0.0.0.0",
      "port": 2087,
      "protocol": "trojan",
      "settings": {
        "clients": []
      },
      "streamSettings": {
        "network": "tcp",
        "security": "none"
      },
      "sniffing": {
        "enabled": true,
        "destOverride": [
          "http",
          "tls"
        ]
      }
    }
  ],
  "outbounds": [
    {
      "protocol": "freedom",
      "tag": "DIRECT"
    },
    {
      "protocol": "blackhole",
      "tag": "BLOCK"
    }
  ],
  "routing": {
    "domainStrategy": "IPIfNonMatch",
    "rules": [
      {
        "ip": [
          "geoip:private"
        ],
        "outboundTag": "BLOCK",
        "type": "field"
      },
      {
        "domain": [
          "geosite:category-ads-all"
        ],
        "outboundTag": "BLOCK",
        "type": "field"
      }
    ]
  }
}
XRAY_EOF

# Generate Reality keys
echo -e "${YELLOW}Генерация ключей Reality...${NC}"
REALITY_KEYS=$(docker exec marzban xray x25519 2>/dev/null || echo "")
if [ -n "$REALITY_KEYS" ]; then
    PRIVATE_KEY=$(echo "$REALITY_KEYS" | grep "Private key:" | awk '{print $3}')
    PUBLIC_KEY=$(echo "$REALITY_KEYS" | grep "Public key:" | awk '{print $3}')

    if [ -n "$PRIVATE_KEY" ]; then
        sed -i "s/\"privateKey\": \"\"/\"privateKey\": \"${PRIVATE_KEY}\"/" /opt/marzban/xray_config.json
        echo -e "${GREEN}Reality Private Key set${NC}"
        echo -e "${YELLOW}Reality Public Key: ${PUBLIC_KEY}${NC}"
        echo "$PUBLIC_KEY" > /opt/marzban/reality_public_key.txt
    fi
fi

# Restart Marzban to apply config
docker restart marzban
sleep 5

# ═══════════════════════════════════════════════════════════════
#  5. SETUP BOT
# ═══════════════════════════════════════════════════════════════
echo -e "${GREEN}[5/6] Настройка Telegram бота...${NC}"

BOT_DIR="/opt/velton-bot"
mkdir -p $BOT_DIR/logs

# Copy bot files (assuming they're uploaded to /tmp/velton-vpn/)
if [ -d "/tmp/velton-vpn" ]; then
    cp -r /tmp/velton-vpn/bot $BOT_DIR/
    cp /tmp/velton-vpn/requirements.txt $BOT_DIR/
fi

# Create virtual environment
cd $BOT_DIR
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt 2>/dev/null || echo "requirements.txt not found, install manually"

# Create .env file
MARZBAN_URL="https://${DOMAIN:-$SERVER_IP}:8443/api"
SUB_PREFIX="https://${DOMAIN:-$SERVER_IP}:8443"

cat > $BOT_DIR/.env << ENV_EOF
BOT_TOKEN=${BOT_TOKEN}
ADMIN_IDS=${ADMIN_ID}

MARZBAN_BASE_URL=${MARZBAN_URL}
MARZBAN_USERNAME=${MARZBAN_USER}
MARZBAN_PASSWORD=${MARZBAN_PASS}

CRYPTOBOT_TOKEN=
CRYPTOBOT_IS_TESTNET=false

DATABASE_URL=sqlite+aiosqlite:///./velton.db

DEFAULT_TRAFFIC_LIMIT_GB=500
SUBSCRIPTION_URL_PREFIX=${SUB_PREFIX}

PRICE_1_MONTH_STARS=120
PRICE_3_MONTHS_STARS=310
PRICE_6_MONTHS_STARS=540
PRICE_12_MONTHS_STARS=900

PRICE_1_MONTH_USD=2.50
PRICE_3_MONTHS_USD=6.10
PRICE_6_MONTHS_USD=11.00
PRICE_12_MONTHS_USD=19.50

PRICE_1_MONTH_RUB=200
PRICE_3_MONTHS_RUB=500
PRICE_6_MONTHS_RUB=899
PRICE_12_MONTHS_RUB=1599

SUPPORT_CHAT_URL=https://t.me/sidneyvpn
CHANNEL_URL=https://t.me/veltonww
ENV_EOF

# Create systemd service for bot
cat > /etc/systemd/system/velton-bot.service << 'SERVICE_EOF'
[Unit]
Description=VelTon VPN Telegram Bot
After=network.target docker.service
Wants=docker.service

[Service]
Type=simple
User=root
WorkingDirectory=/opt/velton-bot
ExecStart=/opt/velton-bot/venv/bin/python -m bot.main
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
SERVICE_EOF

systemctl daemon-reload
systemctl enable velton-bot

echo -e "${GREEN}✅ Бот настроен${NC}"

# ═══════════════════════════════════════════════════════════════
#  6. SSL CERTIFICATE (optional, if domain provided)
# ═══════════════════════════════════════════════════════════════
if [ -n "$DOMAIN" ]; then
    echo -e "${GREEN}[6/6] Настройка SSL сертификата...${NC}"
    apt install -y certbot
    certbot certonly --standalone -d "$DOMAIN" --non-interactive --agree-tos -m admin@$DOMAIN || true

    if [ -f "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" ]; then
        # Configure Marzban to use SSL
        cat >> /opt/marzban/.env << SSL_ENV
UVICORN_SSL_CERTFILE="/etc/letsencrypt/live/$DOMAIN/fullchain.pem"
UVICORN_SSL_KEYFILE="/etc/letsencrypt/live/$DOMAIN/privkey.pem"
SSL_ENV
        docker restart marzban
        echo -e "${GREEN}✅ SSL сертификат установлен${NC}"
    fi
else
    echo -e "${YELLOW}[6/6] Домен не указан — пропуск SSL${NC}"
fi

# ═══════════════════════════════════════════════════════════════
#  DONE
# ═══════════════════════════════════════════════════════════════
echo ""
echo -e "${GREEN}╔═══════════════════════════════════════════╗${NC}"
echo -e "${GREEN}║     ✅ VelTon VPN — Установка завершена!  ║${NC}"
echo -e "${GREEN}╚═══════════════════════════════════════════╝${NC}"
echo ""
echo -e "${BLUE}📋 Итого:${NC}"
echo -e "   🌐 Marzban панель: https://${DOMAIN:-$SERVER_IP}:8443/dashboard"
echo -e "   👤 Логин: ${MARZBAN_USER}"
echo -e "   🔑 Пароль: ${MARZBAN_PASS}"
echo ""
echo -e "${BLUE}📋 Что дальше:${NC}"
echo -e "   1. Загрузи файлы бота в /opt/velton-bot/bot/"
echo -e "   2. Запусти бот: systemctl start velton-bot"
echo -e "   3. Проверь логи: journalctl -u velton-bot -f"
echo -e "   4. Настрой CryptoBot токен в /opt/velton-bot/.env"
echo ""
echo -e "${YELLOW}⚠️  Сохрани этот вывод! Он содержит важные данные.${NC}"
