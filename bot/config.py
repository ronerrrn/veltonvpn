"""VelTon VPN Bot — Configuration."""

from pydantic_settings import BaseSettings
from pydantic import Field
from typing import List
from decimal import Decimal


class Settings(BaseSettings):
    # Telegram
    bot_token: str = ""
    bot_username: str = "VelTonVPN_bot"  # fallback if Bot API is unreachable
    admin_ids: List[int] = Field(default_factory=list)

    # Web & Admin Panel
    web_host: str = "0.0.0.0"
    web_port: int = 8080
    web_admin_username: str = "admin"
    web_admin_password: str = ""
    web_secret_key: str = ""
    site_domain: str = "https://veltonvpn.win"  # Later when domain is purchased, e.g. "https://veltonvpn.com"
    use_site_subscription: bool = True  # False until domain is connected

    # Marzban
    marzban_base_url: str = "https://localhost:8443/api"
    marzban_username: str = "admin"
    marzban_password: str = ""

    # CryptoBot
    cryptobot_token: str = ""
    cryptobot_is_testnet: bool = True

    # Platega (RUB payments: SBP)
    platega_merchant_id: str = ""
    platega_secret: str = ""
    platega_base_url: str = "https://api.payplatform.cc"
    platega_sbp_method: int = 2

    # Database
    database_url: str = "sqlite+aiosqlite:///./velton.db"

    # VPN settings
    default_traffic_limit_gb: int = 500
    subscription_url_prefix: str = "https://localhost:8443"

    # Happ
    # Provider ID from happ-proxy.com. When set, Happ shows the custom
    # per-server descriptions and unlocks its extended subscription features.
    happ_provider_id: str = ""
    # Optional override for the per-server description file.
    happ_descriptions_path: str = ""
    # Optional override for the Happ subscription metadata file
    # (announce text, support and channel links).
    happ_meta_path: str = ""

    # Pricing — Telegram Stars
    price_1_month_stars: int = 85
    price_3_months_stars: int = 210
    price_6_months_stars: int = 365
    price_12_months_stars: int = 610

    # Pricing — USD (CryptoBot)
    price_1_month_usd: Decimal = Decimal("1.69")
    price_3_months_usd: Decimal = Decimal("4.19")
    price_6_months_usd: Decimal = Decimal("7.49")
    price_12_months_usd: Decimal = Decimal("13.49")

    # Pricing — RUB
    price_1_month_rub: int = 135
    price_3_months_rub: int = 339
    price_6_months_rub: int = 609
    price_12_months_rub: int = 1079

    # Links
    support_chat_url: str = "https://t.me/sidneyvpn"
    channel_url: str = "https://t.me/veltonww"

    # Advertiser program
    # Set to false to hide withdrawal requests/payout buttons without code changes.
    advertiser_payouts_enabled: bool = True

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }


settings = Settings()  # type: ignore[call-arg]


# ── Tariff Plans ──────────────────────────────────────────────────────

PLANS = {
    "1month": {
        "name": "1 месяц",
        "days": 30,
        "traffic_gb": 500,
        "stars": settings.price_1_month_stars,
        "usd": settings.price_1_month_usd,
        "rub": settings.price_1_month_rub,
        "emoji": "🟢",
    },
    "3months": {
        "name": "3 месяца",
        "days": 90,
        "traffic_gb": 500,
        "stars": settings.price_3_months_stars,
        "usd": settings.price_3_months_usd,
        "rub": settings.price_3_months_rub,
        "emoji": "🔵",
    },
    "6months": {
        "name": "6 месяцев",
        "days": 180,
        "traffic_gb": 500,
        "stars": settings.price_6_months_stars,
        "usd": settings.price_6_months_usd,
        "rub": settings.price_6_months_rub,
        "emoji": "🟣",
    },
    "12months": {
        "name": "12 месяцев",
        "days": 365,
        "traffic_gb": 500,
        "stars": settings.price_12_months_stars,
        "usd": settings.price_12_months_usd,
        "rub": settings.price_12_months_rub,
        "emoji": "🟡",
    },
}


def get_total_traffic_bytes(plan_key: str) -> int:
    """Return total traffic limit in bytes for a plan."""
    plan = PLANS[plan_key]
    months = plan["days"] / 30
    return int(plan["traffic_gb"] * months * 1024**3)
