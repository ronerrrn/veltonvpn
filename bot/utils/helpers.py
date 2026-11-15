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
    """Format and normalize subscription URL.

    A complete link (as returned by Marzban) is kept untouched; only relative
    paths are prefixed with SUBSCRIPTION_URL_PREFIX.
    """
    if not raw_url:
        return ""
    from bot.config import settings
    from urllib.parse import urlparse

    raw_url = raw_url.strip()
    parsed = urlparse(raw_url)
    if parsed.scheme and parsed.netloc:
        return raw_url

    prefix = settings.subscription_url_prefix.rstrip("/")
    path = raw_url if raw_url.startswith("/") else "/" + raw_url
    return f"{prefix}{path}"


async def resolve_subscription_url(sub) -> str:
    """Return a working token-based subscription link for a DB subscription.

    Older records store a username-based link (``/sub/<marzban_username>``).
    Such a link is replaced with the real Marzban link and saved back to the DB.
    """
    from urllib.parse import urlparse

    from bot.database import crud
    from bot.services.marzban import marzban

    raw = (sub.subscription_url or "").strip()
    path = urlparse(raw).path if urlparse(raw).scheme else raw

    username_path = f"/sub/{sub.marzban_username}"
    is_username_link = path.rstrip("/") == username_path.rstrip("/")

    if sub.marzban_username and (not raw or is_username_link):
        fresh = await marzban.get_subscription_url(sub.marzban_username)
        if fresh and f"/sub/{sub.marzban_username}" not in fresh:
            await crud.update_subscription_url(sub.id, fresh)
            return format_subscription_url(fresh)

    return format_subscription_url(raw)

