"""Shared subscription lookup across the local DB and Marzban."""

from datetime import datetime, timezone
from typing import Any, Optional

from bot.config import settings
from bot.database import crud
from bot.database.models import Subscription
from bot.services.marzban import marzban
from bot.utils.helpers import parse_subscription_query


async def sync_sub_from_marzban_data(
    sub: Subscription,
    marzban_data: Optional[dict[str, Any]],
) -> tuple[str, Optional[datetime]]:
    """Sync local DB ``status`` and ``expires_at`` from a Marzban user/usage dict.

    Returns the live ``(status, expires_at)`` pair (falling back to DB values
    when Marzban data is unavailable).
    """
    live_status = sub.status
    live_expires = sub.expires_at
    if not marzban_data:
        return live_status, live_expires

    changes = {}
    status = str(marzban_data.get("status") or "").strip().lower()
    if status and status != "unknown" and status != sub.status:
        changes["status"] = live_status = status
    limit = marzban_data.get("data_limit")
    if limit is not None and int(limit) != sub.traffic_limit_bytes:
        changes["traffic_limit_bytes"] = int(limit)
    if marzban_data.get("expire"):
        live_expires = datetime.fromtimestamp(
            float(marzban_data["expire"]), timezone.utc
        ).replace(tzinfo=None)
        if live_expires != sub.expires_at:
            changes["expires_at"] = live_expires
            if not sub.expires_at or abs((live_expires - sub.expires_at).total_seconds()) > 60:
                changes.update(notified_24h=False, notified_10h=False, notified_1h=False)
    if changes and await crud.sync_subscription(sub.id, changes, observed=sub):
        for key, value in changes.items():
            setattr(sub, key, value)

    return live_status, live_expires


def build_public_sub_url(
    sub: Optional[Subscription],
    marzban_user: Optional[dict[str, Any]],
    username: str,
    fallback_base_url: str = "",
) -> str:
    """Resolve the best public subscription URL for display/copying."""
    marzban_sub_url = ((marzban_user or {}).get("subscription_url") or "").strip()
    if marzban_sub_url.startswith(("http://", "https://")):
        return marzban_sub_url

    prefix = settings.subscription_url_prefix.strip().rstrip("/")
    req_base = fallback_base_url.strip().rstrip("/")
    site_base = settings.site_domain.strip().rstrip("/")
    if not prefix or (
        ("localhost" in prefix or "127.0.0.1" in prefix)
        and req_base
        and "localhost" not in req_base
        and "127.0.0.1" not in req_base
    ):
        prefix = site_base or req_base

    if marzban_sub_url:
        path = marzban_sub_url.lstrip("/")
        return f"{prefix}/{path}" if prefix else f"/{path}"

    db_url = ((sub.subscription_url if sub else "") or "").strip()
    if db_url.startswith(("http://", "https://")):
        return db_url
    if db_url:
        path = db_url.lstrip("/")
        return f"{prefix}/{path}" if prefix else f"/{path}"

    return f"{prefix}/sub/{username}" if prefix else f"/sub/{username}"


async def resolve_subscription_for_query(
    query: str,
    *,
    allow_marzban_only_by_token: bool = False,
    allow_marzban_only_by_username: bool = False,
    allow_username_lookup: bool = False,
) -> tuple[Optional[Subscription], Optional[dict[str, Any]]]:
    """Find a subscription by URL, token, or (when permitted) Marzban username.

    Resolution order:
    1. Local DB match by stored subscription URL segment (or username if
       ``allow_username_lookup`` is enabled).
    2. Marzban token resolution/verification (handles rotated tokens and
       subscriptions created directly in Marzban when permitted).
    3. Optional Marzban-only bare username fallback (for admin lookups).
    """
    parsed = parse_subscription_query(query)
    if not parsed or not parsed.token_or_user:
        return None, None

    sub = await crud.find_subscription(query, allow_username=allow_username_lookup)
    if sub:
        marzban_user = None
        try:
            marzban_user = await marzban.get_user(sub.marzban_username)
        except Exception:
            pass
        return sub, marzban_user

    resolved = await marzban.resolve_by_token(parsed.token_or_user, parsed.path_prefix)
    if resolved:
        verified = resolved.get("verified")
        if verified is False:
            return None, None

        username = str(resolved.get("username") or "").strip()
        marzban_user = resolved.get("user")
        if username:
            sub = await crud.find_subscription(username, allow_username=True)
            if sub:
                if not marzban_user:
                    try:
                        marzban_user = await marzban.get_user(sub.marzban_username)
                    except Exception:
                        pass
                return sub, marzban_user

            if allow_marzban_only_by_token and verified is True and marzban_user:
                return None, marzban_user

        return None, None

    if allow_marzban_only_by_username and not parsed.is_url:
        try:
            marzban_user = await marzban.get_user(parsed.token_or_user)
        except Exception:
            marzban_user = None
        if marzban_user:
            return None, marzban_user

    return None, None
