"""VelTon VPN Bot — Configuration."""

from pydantic_settings import BaseSettings
from pydantic import Field
from typing import List
from decimal import Decimal

from bot.safe_logging import configure_logging


class Settings(BaseSettings):
    # Telegram
    bot_token: str = ""
    bot_username: str = "VelTonVPN_bot"  # fallback if Bot API is unreachable
    admin_ids: List[int] = Field(default_factory=list)
    required_channel_enabled: bool = False
    required_channel_username: str = Field("veltonww", pattern=r"^@?[A-Za-z0-9_]{5,32}$")
    required_channel_url: str = ""
    channel_check_cache_ttl: int = Field(600, ge=1)

    @property
    def channel_handle(self) -> str:
        return self.required_channel_username.lstrip("@").lower()

    @property
    def join_url(self) -> str:
        return self.required_channel_url or f"https://t.me/{self.channel_handle}"

    # Web & Admin Panel
    web_host: str = "0.0.0.0"
    web_port: int = 8080
    web_admin_username: str = "admin"
    web_admin_password: str = ""
    web_secret_key: str = ""
    web_admin_state_dir: str = ".velton-admin"
    site_domain: str = "https://veltonvpn.win"  # Later when domain is purchased, e.g. "https://veltonvpn.com"
    use_site_subscription: bool = True  # False until domain is connected

    # Marzban
    marzban_base_url: str = "https://localhost:8443/api"
    marzban_ca_file: str = ""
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

    monitor_targets: dict[str, str] = Field(default_factory=dict)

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
        "hide_input_in_errors": True,
    }


configure_logging()
settings = Settings()  # type: ignore[call-arg]


# ── Tariff Plans (Single Source of Truth) ─────────────────────────────

DEVICE_LIMIT = 5  # Advertised allowance only. HWID tracks subscription refreshes.

PLANS = {
    "1month": {
        "name": "1 месяц",
        "title": "1 Месяц",
        "days": 30,
        "traffic_gb": 500,
        "stars": 115,
        "usd": Decimal("1.69"),
        "rub": 135,
        "emoji": "🟢",
        "start_param": "plan_1m",
        "featured": False,
        "badge": None,
        "miniapp_badge": None,
    },
    "3months": {
        "name": "3 месяца",
        "title": "3 Месяца",
        "days": 90,
        "traffic_gb": 500,
        "stars": 285,
        "usd": Decimal("4.19"),
        "rub": 339,
        "emoji": "🔵",
        "start_param": "plan_3m",
        "featured": True,
        "badge": "Хит продаж",
        "miniapp_badge": None,
    },
    "6months": {
        "name": "6 месяцев",
        "title": "6 Месяцев",
        "days": 180,
        "traffic_gb": 500,
        "stars": 510,
        "usd": Decimal("7.49"),
        "rub": 609,
        "emoji": "🟣",
        "start_param": "plan_6m",
        "featured": False,
        "badge": None,
        "miniapp_badge": None,
    },
    "12months": {
        "name": "12 месяцев",
        "title": "12 Месяцев",
        "days": 365,
        "traffic_gb": 500,
        "stars": 915,
        "usd": Decimal("13.49"),
        "rub": 1079,
        "emoji": "🟡",
        "start_param": "plan_12m",
        "featured": False,
        "badge": "Максимум выгоды",
        "miniapp_badge": "ХИТ",
    },
}


# Keep top-ups out of the duration catalog, grants, trials and promo codes.
TRAFFIC_PACKS = {
    "traffic250": dict(traffic_gb=250, rub=79, stars=67, usd=Decimal("0.99"), bonus=10),
    "traffic500": dict(traffic_gb=500, rub=119, stars=101, usd=Decimal("1.49"), bonus=15),
}


def checkout_product(key: str) -> dict:
    if key in TRAFFIC_PACKS:
        pack = TRAFFIC_PACKS[key]
        return {**pack, "name": f"Трафик +{pack['traffic_gb']} ГБ"}
    return PLANS[key]


def get_plan_name(plan_key: str) -> str:
    """Include grants in labels without adding them to the purchase catalog."""
    if plan_key in TRAFFIC_PACKS:
        return checkout_product(plan_key)["name"]
    if plan_key == "trial":
        return "Пробный"
    if plan_key == "promo":
        return "Промокод"
    return PLANS.get(plan_key, {}).get("name", plan_key)


def get_plan_discounts(plan_key: str, base_key: str = "1month") -> dict[str, int]:
    """Return rounded percentage savings vs the base 1-month plan per currency."""
    plan = PLANS[plan_key]
    base = PLANS[base_key]
    months = max(1, round(int(plan["days"]) / 30))
    if months <= 1:
        return {"rub": 0, "stars": 0, "usd": 0}

    discounts: dict[str, int] = {}
    for currency in ("rub", "stars", "usd"):
        base_price = float(base[currency])
        plan_price = float(plan[currency])
        if base_price <= 0:
            discounts[currency] = 0
            continue
        pct = round((1.0 - (plan_price / months) / base_price) * 100)
        discounts[currency] = max(0, pct)
    return discounts


def build_miniapp_plans_payload() -> list[dict]:
    """Serialize PLANS for Mini App initial render and /api/miniapp/data."""
    payload = []
    for key, data in PLANS.items():
        payload.append(
            {
                "key": key,
                "name": data["name"],
                "days": int(data["days"]),
                "trafficGb": int(data["traffic_gb"]),
                "rub": int(data["rub"]),
                "stars": int(data["stars"]),
                "usd": float(data["usd"]),
                "discounts": get_plan_discounts(key),
                "badge": data.get("miniapp_badge"),
            }
        )
    return payload


def get_total_traffic_bytes(plan_key: str) -> int:
    """Return total traffic limit in bytes for a plan."""
    plan = PLANS[plan_key]
    months = plan["days"] / 30
    return int(plan["traffic_gb"] * months * 1024**3)
