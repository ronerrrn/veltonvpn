"""VelTon VPN Bot — Utility helpers."""

import base64
import binascii
from dataclasses import dataclass
from datetime import datetime
import json
import re
from typing import Optional
from urllib.parse import unquote, urlparse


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


@dataclass(frozen=True)
class ParsedSubscriptionQuery:
    """Normalized representation of a user-entered subscription query."""

    raw: str
    token_or_user: str
    path_prefix: str
    is_url: bool


_SCHEME_HOST_RE = re.compile(r"^[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?::\d+)?/")
_NON_HTTP_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_MARZBAN_USERNAME_RE = re.compile(r"^[A-Za-z0-9_@.-]{1,128}$")
_EMPTY_PATH_ONLY_SEGMENTS = {"sub", "subscription", "s"}


def _unwrap_deep_link(text: str) -> str:
    """Extract an embedded HTTP(S) subscription URL from client deep links."""
    if text.lower().startswith(("http://", "https://")):
        return text
    if not _NON_HTTP_SCHEME_RE.match(text):
        return text

    _, _, rest = text.partition("://")
    decoded = unquote(rest)
    for marker in ("https://", "http://"):
        idx = decoded.lower().find(marker)
        if idx != -1:
            return decoded[idx:].strip()
    return text


def parse_subscription_query(query: str) -> Optional[ParsedSubscriptionQuery]:
    """Extract a token or username and path prefix from a URL or raw query."""
    cleaned = (query or "").strip().strip("\"'«»<>")
    if not cleaned:
        return None

    cleaned = _unwrap_deep_link(cleaned)
    looks_like_url = (
        "://" in cleaned
        or cleaned.startswith("/")
        or bool(_SCHEME_HOST_RE.match(cleaned))
    )

    if looks_like_url:
        to_parse = cleaned
        if "://" not in to_parse and not to_parse.startswith("/"):
            to_parse = f"https://{to_parse}"
        parsed = urlparse(to_parse)
        segments = [unquote(seg) for seg in parsed.path.split("/") if seg]
        if len(segments) >= 2 and segments[-1].lower() == "info":
            segments.pop()
        if not segments or (
            len(segments) == 1 and segments[0].lower() in _EMPTY_PATH_ONLY_SEGMENTS
        ):
            return None
        token_or_user = segments[-1].strip()
        if not token_or_user:
            return None
        path_prefix = "/" + "/".join(segments[:-1]) if len(segments) > 1 else "/sub"
        return ParsedSubscriptionQuery(
            raw=cleaned,
            token_or_user=token_or_user,
            path_prefix=path_prefix,
            is_url=True,
        )

    return ParsedSubscriptionQuery(
        raw=cleaned,
        token_or_user=cleaned,
        path_prefix="/sub",
        is_url=False,
    )


def decode_marzban_token(token: str) -> Optional[str]:
    """Decode a Marzban subscription token to extract the candidate username.

    Marzban encodes tokens as:
        base64(f"{username},{timestamp}").rstrip("=") + <10-char signature>
    Legacy Marzban versions also used standard JWTs (header.payload.signature).
    """
    token = (token or "").strip()
    if not token or any(ch.isspace() for ch in token):
        return None

    # Legacy JWT format
    if token.count(".") == 2:
        parts = token.split(".")
        payload_b64 = parts[1].replace("+", "-").replace("/", "_")
        payload_b64 += "=" * (-len(payload_b64) % 4)
        try:
            payload = json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
        except (binascii.Error, UnicodeDecodeError, ValueError):
            return None
        if isinstance(payload, dict) and payload.get("access") == "subscription":
            sub = str(payload.get("sub") or payload.get("username") or "").strip()
            if sub and _MARZBAN_USERNAME_RE.match(sub):
                return sub
        return None

    # Modern Marzban hashed token: unpadded base64(username,ts) + 10-char signature
    if len(token) <= 10:
        return None

    payload_b64 = token[:-10].replace("+", "-").replace("/", "_").rstrip("=")
    if not payload_b64:
        return None
    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    try:
        decoded = base64.urlsafe_b64decode(padded).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return None

    if "," not in decoded:
        return None
    username, ts = decoded.rsplit(",", 1)
    if ts.isdigit() and len(ts) >= 9 and _MARZBAN_USERNAME_RE.match(username):
        return username
    return None


def is_public_site_url(url: str) -> bool:
    """True if ``url`` points to the website's own configured public domain."""
    from bot.config import settings

    parsed = urlparse(url)
    site = urlparse(settings.site_domain)
    if not parsed.hostname or not site.hostname:
        return False

    def default_port(parts) -> int:
        return parts.port or (443 if parts.scheme == "https" else 80)

    return (
        parsed.hostname.lower() == site.hostname.lower()
        and default_port(parsed) == default_port(site)
    )

