<div align="center">

[🇷🇺 Русский](README.md) | **🇬🇧 English**

</div>

# 🌐 VelTon VPN — Architecture & Technical Overview

Before upgrading, review [TLS, logging and mandatory web admin 2FA](docs/hardening.md). Run `python -m web.admin_security setup` from the service directory in a private terminal.

Comprehensive infrastructure for a commercial VPN service combining a management Telegram bot, a web service (landing storefront, client portal, and admin panel), a centralized database, and a Marzban node management panel powered by Xray Core.

---

## 🏛 System Architecture

The service is built on a modular architecture: user interfaces (the Telegram bot and web application) interact with a unified data layer (SQLite / SQLAlchemy) and synchronize with the Marzban panel via its REST API for automated key and subscription management.

```
                   ┌──────────────────────────┐
                   │     Telegram Client      │
                   └────────────┬─────────────┘
                                │ (Telegram Bot API)
                                ▼
 ┌──────────────────────┐  ┌──────────────────────┐
 │     Web Browser      │  │     VelTon Bot       │
 │  (Client / Admin)    │  │    (aiogram 3.x)     │
 └──────────┬───────────┘  └──────────┬───────────┘
            │                         │
 (HTTP/SSL) │                         │ (ORM / Async)
            ▼                         ▼
 ┌──────────────────────┐     ┌──────────────────────┐
 │      Web Service     │────▶│      SQLite DB       │
 │  (FastAPI / Uvicorn) │◀───▶│ (Users,              │
 └──────────┬───────────┘     │  subscriptions,      │
            │                 │  payments, promos)   │
            │                 └──────────────────────┘
            │ (Marzban REST API)      ▲
            └───────────┬─────────────┘
                        │
                        ▼
            ┌───────────────────────┐
            │     Marzban Panel     │
            │   (Node Management)   │
            └───────────┬───────────┘
                        │
                        ▼
            ┌───────────────────────┐
            │       Xray Core       │
            │ (VLESS Reality /      │
            │  VMess / Shadowsocks) │
            └───────────────────────┘
```

---

## 🧩 System Components

### 1. Telegram Interface (`/bot`)
- **Engine**: Asynchronous `aiogram 3.x` framework.
- **Features**:
  - User flows (`/start`, `/buy`, `/sub`, `/profile`, `/howto`, referral and bonus systems, 50% advertiser affiliate program, promo code activation).
  - Automated subscription expiration notifications (`expiry_notifier.py`).
  - Payment gateway integrations (Telegram Stars, CryptoBot, Platega SBP) and bonus balance payments.
  - Bot admin interface (statistics, broadcast messaging, user and promo code management, withdrawal requests).

### 2. Web Interface (`/web`)
- **Frontend**: Home page (`/`), subscription portal (`/subscription`) and Telegram Mini App (`/app`).
  - Open the home page menu to reach Telegram, compare plans, rent a server, set up a device, review rewards or check a subscription. Existing section links still work.
  - Use the left and right controls to switch between three sculptures and the pause button to stop automatic motion. Scrolling unfolds the sculpture into ribbons. The down arrow jumps straight to the plans.
  - The scene automatically reduces resolution and detail when frames consistently take too long to render. It restores full quality once the frame rate stabilizes at a higher level. Reduced motion, data saver or unavailable WebGL 2 leave a still frame in place.
  - Navigation, currency selection, instructions and FAQ work without JavaScript. The server request form requires JavaScript. Visitors can also contact the manager directly.
  - The wordmark and stills for desktop, mobile, the menu and the server rental section live in `web/static/horizon/`. The home page loads `home.css` and `horizon.js` with no extra build step or external libraries.
- **Backend (`app.py`, `auth.py`, `routes/`)**:
  - **Public storefront**: Overview of features, pricing plans, and custom personal server requests.
  - **Client Portal / Subscription Check (`/subscription`)**: View traffic limits, bandwidth usage, key expiration time, and dynamic QR code generation.
  - **Subscription Endpoint (`/sub/{token}`)**: Universal config delivery route for VPN clients (Happ, Streisand, v2rayNG, Nekobox, FoXray) with Happ metadata support.
  - **Web Admin Panel (`/admin`, `/admin-panel`)**: Node monitoring, issuing and extending subscriptions, resetting traffic, managing promo codes and server requests.

### 3. Database (`velton.db`)
- **DBMS**: SQLite via an asynchronous SQLAlchemy layer.
- **Stored Entities**:
  - User profiles and bindings to Telegram IDs / tokens.
  - Subscription records, traffic limits, expiration dates.
  - Transaction logs and payment history.
  - Promo codes, referral links, advertiser commissions, and payout history.

### 4. VPN Core & Node Management
- **Control Panel**: [Marzban](https://github.com/Gozargah/Marzban) with token-based authentication over REST API.
- **Transport Layer**: Xray Core.
- **Supported Protocols**:
  - **VLESS + Reality**: Primary protocol featuring modern TLS encryption, stable connectivity, and high speed.
  - **VMess / Shadowsocks**: Fallback protocols for compatibility with third-party clients.

---

## Required channel membership

Make the bot an administrator of the public channel. Set `REQUIRED_CHANNEL_ENABLED=true` in the local environment for both services and configure the username, join URL and cache TTL as shown in `.env.example`. Restart both processes with the same SQLite database. The shared cache table is created automatically. Set the flag to `false` and restart both services to disable the check.

Membership events update access for all users, including admins. If an event is missed, the next action after cache expiry checks Telegram again (10 minutes for members by default, up to 30 seconds for non-members). Manual checks are limited to one every 3 seconds. Temporary outages allow up to 5 extra minutes for previously verified members. Referral attribution survives onboarding. Leaving the channel blocks the bot menu and Mini App actions while preserving existing VPN keys, support and payment settlement.

## Pricing Plans

One subscription covers 5 devices (`DEVICE_LIMIT` in `bot/config.py`). HWID tracks subscription refreshes. The server does not enforce a concurrent connection cap.

- **1 month**: 135 ₽ · 115 ⭐ · $1.69 USD
- **3 months**: 339 ₽ · 285 ⭐ · $4.19 USD
- **6 months**: 609 ₽ · 510 ⭐ · $7.49 USD
- **12 months**: 1079 ₽ · 915 ⭐ · $13.49 USD

### Extra traffic

Choose /sub → «Докупить трафик» in the bot or «Оплата» → «Трафик» in the Mini App. A valid subscription with a finite quota qualifies, including trials and accounts that have exhausted their allowance. Packages stack without changing the key, expiry or usage counter.

| Pack | SBP | Telegram Stars | CryptoBot | Referrer bonus |
| --- | ---: | ---: | ---: | ---: |
| 250 GB | 79 ₽ | 67 | 0.99 USDT | 10 |
| 500 GB | 119 ₽ | 101 | 1.49 USDT | 15 |

Configure sizes, prices and rewards in `TRAFFIC_PACKS` in `bot/config.py`. Each paid pack earns the listed bonus for a regular referrer or the existing 50% commission for an advertiser. The first paid month still qualifies for its own bonus. Use bonuses for the entire pack or pay the remainder via SBP. Fully bonus-funded purchases earn no rewards or commission.

Back up SQLite and update the bot and web service together. Startup creates the `traffic_orders` table. See the [operations guide](docs/operations.md).

---

## 💳 RUB Payments (Platega / SBP)

RUB payments are processed via Platega: the user receives a QR code or a banking app link, and the subscription is activated automatically upon receiving the callback.

Environment variables:

```env
PLATEGA_MERCHANT_ID=your_merchant_id
PLATEGA_SECRET=your_secret_key
PLATEGA_BASE_URL=https://api.payplatform.cc
PLATEGA_SBP_METHOD=2
```

In your Platega dashboard → **Settings → Callback URLs**, specify:

```
https://veltonvpn.win/api/payments/platega/callback
```

The callback verifies the `X-MerchantId` / `X-Secret` headers, payment amount, and currency. Duplicate notifications and manual status checks are idempotent: the subscription is granted only once.

---

## 📁 Repository Structure

Based on the actual project file layout:

```
veltonvpn/
├── bot/                           # Telegram bot source code
│   ├── database/                  # DB initialization, SQLAlchemy models, CRUD
│   │   ├── __init__.py
│   │   ├── crud.py
│   │   └── models.py
│   ├── handlers/                  # Command and dialog handlers (aiogram)
│   │   ├── admin.py
│   │   ├── advertiser.py
│   │   ├── start.py
│   │   └── subscription.py
│   ├── keyboards/                 # Keyboards and inline markup
│   │   └── inline.py
│   ├── services/                  # External integrations and business logic
│   │   ├── activation.py
│   │   ├── expiry_notifier.py
│   │   ├── marzban.py
│   │   ├── payment.py
│   │   ├── platega.py
│   │   ├── referral.py
│   │   └── subscription_lookup.py
│   ├── utils/                     # Helper utilities
│   │   ├── bot_info.py
│   │   ├── helpers.py
│   │   └── notify.py
│   ├── config.py                  # Bot, web, and environment configuration (.env)
│   ├── main.py                    # Bot entry point
│   └── __init__.py
├── deploy/                        # Infrastructure scripts and configs
│   ├── deploy_bot.ps1             # Deployment script (PowerShell)
│   ├── deploy_bot.sh              # Deployment script (Bash)
│   ├── nginx-site.conf            # Nginx reverse proxy configuration
│   ├── setup_server.sh            # Initial OS environment setup
│   ├── velton-sub-headers         # Subscription headers sync script/units
│   ├── velton-sub-headers.path
│   ├── velton-sub-headers.service
│   └── velton-web.service         # Systemd service unit for the web app
├── docs/                          # Service legal documents
│   ├── privacy.md
│   ├── refund.md
│   └── terms.md
├── tests/                         # Automated tests (unittest)
│   ├── test_expiry_notifier.py
│   ├── test_platega_amounts.py
│   ├── test_subscription_lookup.py
│   └── test_web_optimization.py
├── web/                           # Service web application
│   ├── routes/                    # Routing (api, miniapp, pages, platega, sub_proxy)
│   ├── static/                    # Static assets (CSS, JS, fonts, icons)
│   ├── templates/                 # Jinja2 page and admin templates
│   ├── app.py                     # Core logic and FastAPI initialization
│   ├── auth.py                    # Admin authentication
│   └── __init__.py
├── .env.example                   # Environment variables template
├── .gitignore
├── deploy.py                      # Deployment automation script ([OpenSSH](docs/operations.md))
├── deploy_to_server.bat           # Quick Windows deployment launcher
├── happ_descriptions.json         # Server descriptions for Happ client
├── happ_meta.json                 # Subscription metadata for Happ client
├── requirements.txt               # Python dependencies
├── run_web.py                     # Web application entry point
├── start_web.bat                  # Local Windows web startup batch file
├── README.md                      # Project architecture documentation (RU)
└── README.en.md                   # Project architecture documentation (EN)
```

---

## Running locally on Windows

Create the environment in the project root and install dependencies once. CI uses Python 3.11.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\start_web.bat
```

`start_web.bat` and `deploy_to_server.bat` look for Python in `.venv`, then `venv`, then PATH. No activation is needed. Repeat the install step after changes to `requirements.txt`. The default local URL is [127.0.0.1:8080](http://127.0.0.1:8080/).

Run `deploy_to_server.bat --check-ssh` to test the SSH connection without sending files. See [deployment instructions](docs/operations.md#деплой) for archive verification and releases.

## 🛠 Tech Stack

| Area | Technology |
|---|---|
| **Language** | Python 3.10+ |
| **Telegram Bot** | `aiogram 3.x` |
| **Database & ORM** | SQLite (`aiosqlite`), SQLAlchemy (Async) |
| **Web Server & API** | FastAPI, Uvicorn, Jinja2, Nginx (Reverse Proxy), Systemd |
| **VPN Core & Panel** | Marzban, Xray-Core |
| **Network Protocols** | VLESS (XTLS Reality), VMess, Shadowsocks |
| **Payment Integrations** | Telegram Stars API, CryptoBot API, Platega (SBP) |
