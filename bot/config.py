"""VelTon VPN Bot — Configuration."""

from pydantic_settings import BaseSettings
from pydantic import Field
from typing import List
from decimal import Decimal


class Settings(BaseSettings):
    # Telegram
    bot_token: str = ""
    admin_ids: List[int] = Field(default_factory=list)

    # Web & Admin Panel
    web_host: str = "0.0.0.0"
    web_port: int = 8080
    web_admin_username: str = "admin"
    web_admin_password: str = "admin123"
    web_secret_key: str = "<REDACTED_SECRET>"
    site_domain: str = "https://veltonvpn.win"  # Later when domain is purchased, e.g. "https://veltonvpn.com"
    use_site_subscription: bool = True  # False until domain is connected

    # Marzban
    marzban_base_url: str = "https://localhost:8443/api"
    marzban_username: str = "admin"
    marzban_password: str = "admin"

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

    # Pricing — Telegram Stars
    price_1_month_stars: int = 120
    price_3_months_stars: int = 310
    price_6_months_stars: int = 540
    price_12_months_stars: int = 900

    # Pricing — USD (CryptoBot)
    price_1_month_usd: Decimal = Decimal("2.50")
    price_3_months_usd: Decimal = Decimal("6.10")
    price_6_months_usd: Decimal = Decimal("11.00")
    price_12_months_usd: Decimal = Decimal("19.50")

    # Pricing — RUB
    price_1_month_rub: int = 200
    price_3_months_rub: int = 500
    price_6_months_rub: int = 899
    price_12_months_rub: int = 1599

    # Links
    support_chat_url: str = "https://t.me/sidneyvpn"
    channel_url: str = "https://t.me/veltonww"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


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
