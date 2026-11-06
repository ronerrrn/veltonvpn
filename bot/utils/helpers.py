"""VelTon VPN Bot — Utility helpers."""

from datetime import datetime
from typing import Optional
import re


def format_bytes(size_bytes: int) -> str:
    """Format bytes to human-readable string."""
    if size_bytes <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    i = 0
    size = float(size_bytes)
    while size >= 1024 and i < len(units) - 1:
        size /= 1024
        i += 1
    return f"{size:.1f} {units[i]}"


def format_remaining_time(expires_at: Optional[datetime]) -> str:
    """Format remaining time until expiration."""
    if expires_at is None:
        return "∞"
    now = datetime.utcnow()
    delta = expires_at - now
    if delta.total_seconds() <= 0:
        return "Истёк"
    days = delta.days
    hours = delta.seconds // 3600
    if days > 0:
        return f"{days}д {hours}ч"
    return f"{hours}ч {(delta.seconds % 3600) // 60}м"


def generate_vpn_username(telegram_id: int, tg_username: Optional[str] = None) -> str:
    """Generate a unique VPN username from Telegram ID/username.

    The Marzban username is used as the display name in VPN clients.
    Format: VelTonVPN_username  or  VelTonVPN_id
    Marzban allows: a-z, A-Z, 0-9, _
    """
    if tg_username:
        # Clean username: keep only alphanumeric and underscore
        clean = re.sub(r"[^a-zA-Z0-9_]", "", tg_username)
        if clean:
            return f"VelTonVPN_{clean}"
    return f"VelTonVPN_{telegram_id}"


def escape_md(text: str) -> str:
    """Escape special characters for MarkdownV2."""
    special_chars = r"_*[]()~`>#+-=|{}.!"
    result = ""
    for char in text:
        if char in special_chars:
            result += f"\\{char}"
        else:
            result += char
    return result


def format_subscription_url(raw_url: Optional[str]) -> str:
    """Format and normalize subscription URL to use domain prefix."""
    if not raw_url:
        return ""
    from bot.config import settings
    from urllib.parse import urlparse

    prefix = settings.subscription_url_prefix.rstrip("/")
    parsed = urlparse(raw_url)
    if parsed.scheme and parsed.netloc:
        path = parsed.path
    else:
        path = raw_url

    if not path.startswith("/"):
        path = "/" + path
    return f"{prefix}{path}"

