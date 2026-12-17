"""VelTon VPN — Subscription Proxy & Web Delivery Endpoint.

Enables issuing subscription links directly via this website:
    https://<domain>/sub/<token_or_username>

When a VPN app (Streisand, Happ, v2rayNG, Shadowrocket, Nekobox) requests this URL:
    Returns the raw subscription config from Marzban or DB.
When a human opens it in a browser:
    Shows a clean monochrome web dashboard with QR code and instructions.
"""

import base64
import binascii
from contextlib import nullcontext
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, quote, unquote, urlparse

import aiohttp
from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse
from loguru import logger

from bot.services.transport import checked_url
from bot.config import settings
from bot.services import devices
from bot.services.marzban import marzban
from bot.services.subscription_lookup import resolve_subscription_for_query
from bot.utils.helpers import format_bytes, format_remaining_time, is_public_site_url

router = APIRouter(tags=["subscription-proxy"])

# Happ can show a custom subtitle under a server only with a premium
# Provider ID from happ-proxy.com. To keep the labels visible for everyone,
# the text is appended to the server title instead:
#   🇫🇮 Finland  ->  🇫🇮 Finland · VLESS · для нейросетей
#
# Texts live in happ_descriptions.json so they can be edited on the server
# without touching the code:
#   {
#     "auto-vless": "автовыбор сервера VLESS",
#     "vlessws":    "VLESS · для нейросетей",
#     "ss:8388":    "Shadowsocks · TCP+UDP"
#   }
# Keys: VLESS/VMess "path" without a leading slash, or "ss:<port>".
_TITLE_SEPARATOR = " · "
_DEFAULT_DESCRIPTIONS_PATH = Path(__file__).resolve().parents[2] / "happ_descriptions.json"
_DESCRIPTIONS_CACHE: tuple[float, dict[str, str]] | None = None
_DEFAULT_META_PATH = Path(__file__).resolve().parents[2] / "happ_meta.json"
_META_CACHE: tuple[float, dict[str, str]] | None = None


def _happ_meta_path() -> Path:
    override = (settings.happ_meta_path or "").strip()
    return Path(override).expanduser() if override else _DEFAULT_META_PATH


def _load_happ_meta() -> dict[str, str]:
    """Read Happ subscription metadata (links and announcement).

    The file is re-read when its mtime changes, so edits apply on the next
    subscription request without restarting the service.
    """
    global _META_CACHE

    path = _happ_meta_path()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    if _META_CACHE and _META_CACHE[0] == mtime:
        return _META_CACHE[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    cleaned = {str(k): str(v).strip() for k, v in data.items() if str(v).strip()}
    _META_CACHE = (mtime, cleaned)
    return cleaned


def _happ_descriptions_path() -> Path:
    override = (settings.happ_descriptions_path or "").strip()
    return Path(override).expanduser() if override else _DEFAULT_DESCRIPTIONS_PATH


def _load_happ_descriptions() -> dict[str, str]:
    """Read the per-server Happ subtitles, reloading on file changes."""
    global _DESCRIPTIONS_CACHE

    path = _happ_descriptions_path()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    if _DESCRIPTIONS_CACHE and _DESCRIPTIONS_CACHE[0] == mtime:
        return _DESCRIPTIONS_CACHE[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    cleaned = {str(k): str(v).strip() for k, v in data.items() if str(v).strip()}
    _DESCRIPTIONS_CACHE = (mtime, cleaned)
    return cleaned


def _entry_key(scheme: str, url_without_fragment: str) -> Optional[str]:
    """Return the description key for a single subscription entry."""
    parsed = urlparse(url_without_fragment)
    if scheme in ("vless", "trojan", "socks"):
        path = (parse_qs(parsed.query).get("path") or [""])[0]
        return path.strip("/") or None
    if scheme == "ss":
        try:
            port = parsed.port
        except ValueError:
            port = None
        return f"ss:{port}" if port else None
    return None


def _append_suffix(title: str, description: str) -> str:
    """Append the description to a server title once, with a separator."""
    title = title.strip()
    description = description.strip()
    if not description:
        return title
    if not title:
        return description
    if description.casefold() in title.casefold():
        return title
    return f"{title}{_TITLE_SEPARATOR}{description}"


def _inject_happ_descriptions(text: bytes) -> bytes:
    """Add the configured labels to every matching server title."""
    descriptions = _load_happ_descriptions()
    if not descriptions:
        return text

    result: list[bytes] = []
    for line in text.split(b"\n"):
        raw = line.rstrip(b"\r")
        if b"://" not in raw:
            result.append(raw)
            continue
        try:
            entry = raw.decode("utf-8")
        except UnicodeDecodeError:
            result.append(raw)
            continue

        scheme, _, rest = entry.partition("://")
        scheme = scheme.lower()

        if scheme == "vmess":
            payload = rest.split("#", 1)[0]
            padded = payload + "=" * (-len(payload) % 4)
            try:
                data = json.loads(base64.b64decode(padded))
            except (binascii.Error, ValueError):
                result.append(raw)
                continue
            key = str(data.get("path") or "").strip("/")
            description = descriptions.get(key)
            if description:
                data["ps"] = _append_suffix(str(data.get("ps") or ""), description)
                data.pop("serverDescription", None)
                encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
                entry = "vmess://" + base64.b64encode(encoded.encode("utf-8")).decode("ascii")
            result.append(entry.encode("utf-8"))
            continue

        body, separator, fragment = entry.partition("#")
        key = _entry_key(scheme, body)
        description = descriptions.get(key) if key else None
        if description and separator:
            raw_title, qmark, params = fragment.partition("?")
            title = unquote(raw_title)
            new_title = _append_suffix(title, description)
            if new_title != title:
                entry = f"{body}#{quote(new_title, safe='')}"
                if qmark:
                    entry += f"?{params}"
        result.append(entry.encode("utf-8"))

    return b"\n".join(result)


def _add_happ_descriptions(content: bytes) -> bytes:
    """Decode a subscription body, add subtitles, and encode it back.

    Marzban serves subscriptions base64-encoded by default. Plain-text bodies
    are handled too, in case the upstream switches format.
    """
    compact = b"".join(content.split())
    try:
        decoded = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        decoded = None

    if decoded is not None and b"://" in decoded:
        return base64.b64encode(_inject_happ_descriptions(decoded))

    if b"://" in content:
        return _inject_happ_descriptions(content)

    return content


_INACTIVE_REASONS = {
    "expired": (
        "⛔ Подписка истекла",
        "⛔ Подписка истекла. Продлите доступ в боте",
    ),
    "limited": (
        "⛔ Трафик исчерпан",
        "⛔ Трафик исчерпан. Продлите или обновите тариф в боте",
    ),
    "disabled": (
        "⛔ Подписка отключена",
        "⛔ Подписка отключена. Обратитесь в поддержку или продлите в боте",
    ),
}


def _inactive_subscription_reason(
    sub,
    marzban_user_info: Optional[dict],
) -> Optional[str]:
    """Return the reason a subscription cannot serve configs, or None if active."""
    now_ts = datetime.now(timezone.utc).timestamp()

    if marzban_user_info:
        m_status = str(marzban_user_info.get("status") or "").strip().lower()
        if m_status in _INACTIVE_REASONS:
            return m_status
        if m_status == "on_hold":
            return None

        expire_ts = marzban_user_info.get("expire")
        if expire_ts and float(expire_ts) <= now_ts:
            return "expired"

        data_limit = marzban_user_info.get("data_limit") or 0
        used_traffic = marzban_user_info.get("used_traffic") or 0
        if data_limit > 0 and used_traffic >= data_limit:
            return "limited"

        if m_status == "active":
            return None

    db_status = str(getattr(sub, "status", "") or "").strip().lower()
    if db_status in _INACTIVE_REASONS:
        return db_status
    if db_status in ("canceled", "cancelled"):
        return "disabled"

    expires_at = getattr(sub, "expires_at", None)
    if expires_at is not None:
        exp_utc = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=timezone.utc)
        if exp_utc.timestamp() <= now_ts:
            return "expired"

    return None


def _build_subscription_headers(
    *,
    content_type: str = "text/plain; charset=utf-8",
    update_interval: str = "24",
    userinfo: Optional[str] = None,
    announce_override: Optional[str] = None,
    page_url_override: Optional[str] = None,
) -> dict[str, str]:
    """Build standard Happ/VPN-client response headers."""
    headers: dict[str, str] = {
        "Content-Type": content_type,
        "profile-title": "VelTon VPN",
        "profile-update-interval": update_interval,
    }
    if userinfo:
        headers["subscription-userinfo"] = userinfo

    provider_id = (settings.happ_provider_id or "").strip()
    if provider_id:
        headers["providerid"] = provider_id

    # Standard Happ fields (no premium Provider ID needed):
    #   profile-web-page-url -> left button (info)
    #   support-url          -> right button (Telegram icon)
    #   announce             -> text under the status row
    meta = _load_happ_meta()
    page_url = page_url_override or meta.get("support_url", "")
    channel_url = meta.get("channel_url", "")
    announce = announce_override if announce_override is not None else meta.get("announce", "")

    if page_url:
        headers["profile-web-page-url"] = page_url
    if channel_url:
        headers["support-url"] = channel_url
    if announce:
        encoded = base64.b64encode(announce.encode("utf-8")).decode("ascii")
        headers["announce"] = f"base64:{encoded}"

    return headers


def _build_inactive_stub_response(
    reason: str,
    sub,
    marzban_user_info: Optional[dict],
) -> Response:
    """Return a base64 VLESS stub telling the user to renew their subscription."""
    title_label, announce_prefix = _INACTIVE_REASONS[reason]
    bot_handle = (settings.bot_username or "").strip().lstrip("@")

    labels = [title_label]
    if bot_handle:
        labels.append(f"💳 Продлить → @{bot_handle}")
        announce_text = f"{announce_prefix} @{bot_handle}"
        page_url = f"https://t.me/{bot_handle}"
    else:
        labels.append("💳 Продлите подписку в боте")
        announce_text = announce_prefix
        page_url = None

    dummy_uris = [
        f"vless://00000000-0000-0000-0000-000000000000@127.0.0.1:443"
        f"?encryption=none&security=none&type=tcp#{quote(label, safe='')}"
        for label in labels
    ]
    body = base64.b64encode("\n".join(dummy_uris).encode("utf-8"))

    if marzban_user_info:
        used = int(marzban_user_info.get("used_traffic") or 0)
        total = int(marzban_user_info.get("data_limit") or 0)
        expire = int(marzban_user_info.get("expire") or 0)
    else:
        used = 0
        total = int(getattr(sub, "traffic_limit_bytes", 0) or 0)
        expires_at = getattr(sub, "expires_at", None)
        if expires_at is not None:
            exp_utc = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=timezone.utc)
            expire = int(exp_utc.timestamp())
        else:
            expire = 0

    userinfo = f"upload=0; download={used}; total={total}; expire={expire}"
    headers = _build_subscription_headers(
        update_interval="1",
        userinfo=userinfo,
        announce_override=announce_text,
        page_url_override=page_url,
    )
    return Response(content=body, status_code=200, headers=headers)


@router.get("/sub/{token_or_user}")
async def serve_subscription(
    token_or_user: str,
    request: Request,
    user_agent: Optional[str] = Header(default=""),
    accept: Optional[str] = Header(default=""),
):
    """Serve VPN subscription for either VPN clients or browsers."""
    # Find DB-registered subscription by token, URL, or username
    sub, marzban_user_info = await resolve_subscription_for_query(
        token_or_user,
        allow_marzban_only_by_token=False,
        allow_marzban_only_by_username=False,
        allow_username_lookup=False,
    )

    # Detect if request is from a browser or VPN client
    ua = (user_agent or "").lower()
    acc = (accept or "").lower()
    is_vpn_client = any(
        client in ua
        for client in [
            "v2ray", "streisand", "sing-box", "shadowrocket",
            "happ", "nekobox", "foxray", "clash", "karing",
            "surge", "quantumult", "curl", "wget"
        ]
    ) or "text/plain" in acc or request.query_params.get("raw") == "1"

    # Only subscriptions registered in our database are served.
    # This prevents exposing arbitrary Marzban users by guessing a username.
    if not sub:
        if is_vpn_client:
            return PlainTextResponse("Subscription not found", status_code=404)
        raise HTTPException(status_code=404, detail="Subscription not found")

    # Marzban sub url resolution.
    # Always build the upstream URL from Marzban itself (internal origin), because
    # the URL stored in the DB may point back to this very endpoint.
    marzban_sub_url = None

    sub_path = ((marzban_user_info or {}).get("subscription_url") or "").strip()
    if sub_path:
        # Marzban may return either a full URL or a relative path — keep only the path
        if "://" in sub_path:
            sub_path = urlparse(sub_path).path
        if not sub_path.startswith("/"):
            sub_path = "/" + sub_path
        marzban_sub_url = f"{marzban.subscription_base_url()}{sub_path}"
    elif sub.subscription_url and not is_public_site_url(sub.subscription_url):
        stored_path = urlparse(sub.subscription_url).path
        marzban_sub_url = f"{marzban.subscription_base_url()}/{stored_path.lstrip('/')}"

    # If this is a VPN client requesting configs
    if is_vpn_client:
        inactive_reason = _inactive_subscription_reason(sub, marzban_user_info)
        if inactive_reason:
            return _build_inactive_stub_response(inactive_reason, sub, marzban_user_info)

        if not marzban_sub_url:
            raise HTTPException(status_code=404, detail="Subscription not found")

        digest = devices.device_hash(sub.id, request.headers.get("x-hwid", ""))
        if digest and await devices.is_blocked(sub.id, digest):
            raise HTTPException(status_code=403, detail="Обновление на устройстве отключено")

        try:
            # Proxy request to Marzban subscription endpoint (reuse pooled client when available)
            pooled_client = getattr(request.app.state, "http_client", None)
            use_pooled = pooled_client is not None and not pooled_client.closed
            session_cm = nullcontext(pooled_client) if use_pooled else aiohttp.ClientSession()
            async with session_cm as session:
                async with session.get(
                    checked_url(marzban_sub_url),
                    headers={"User-Agent": user_agent or "VelTonVPN/1.0"},
                    ssl=marzban.tls,
                    allow_redirects=False,
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as resp:
                    if 300 <= resp.status < 400:
                        raise RuntimeError("Subscription redirect refused")
                    content = await resp.read()
                    resp_status = resp.status
                    resp_headers = resp.headers

            if digest and resp_status == 200 and content:
                allowed = await devices.record_refresh(
                    sub.id, digest, request.headers.get("x-device-os", ""),
                    request.headers.get("x-device-model", ""),
                )
                if not allowed:
                    return PlainTextResponse("Обновление на устройстве отключено", status_code=403)

            if "happ" in ua:
                content = _add_happ_descriptions(content)
            headers = _build_subscription_headers(
                content_type=resp_headers.get("Content-Type", "text/plain; charset=utf-8"),
                userinfo=resp_headers.get("subscription-userinfo"),
            )
            headers["Cache-Control"] = "private, no-store"
            return Response(content=content, status_code=resp_status, headers=headers)
        except Exception as e:
            logger.error(f"Subscription proxy error for {sub.marzban_username}: {e}")
            return PlainTextResponse(
                "# VelTon VPN Subscription temporarily unavailable",
                status_code=502,
            )

    # Otherwise: Render web page for user
    templates = request.app.state.templates

    # Calculate status and usage
    used_traffic = 0
    data_limit = (sub.traffic_limit_bytes if sub else 0) or (settings.default_traffic_limit_gb * 1024**3)
    expires_at = sub.expires_at if sub else None
    status_str = sub.status if sub else "unknown"

    if marzban_user_info:
        used_traffic = marzban_user_info.get("used_traffic", 0) or 0
        limit_from_panel = marzban_user_info.get("data_limit")
        if limit_from_panel:
            data_limit = limit_from_panel
        expire_ts = marzban_user_info.get("expire")
        if expire_ts:
            expires_at = datetime.fromtimestamp(
                expire_ts, tz=timezone.utc
            ).replace(tzinfo=None)
        status_str = marzban_user_info.get("status", status_str)

    traffic_percent = min(100, int((used_traffic / data_limit * 100))) if data_limit > 0 else 0
    days_left = max(0, (expires_at - datetime.utcnow()).days) if expires_at else 0

    # Subscription link to show/copy — the public URL the user actually opened
    display_sub_url = str(request.url)

    return templates.TemplateResponse(
        request=request,
        name="sub_view.html",
        context={
            "sub": sub,
            "marzban_user": marzban_user_info,
            "token": token_or_user,
            "status": status_str,
            "used_traffic_str": format_bytes(used_traffic),
            "data_limit_str": format_bytes(data_limit),
            "traffic_percent": traffic_percent,
            "expires_at": expires_at.strftime("%d.%m.%Y %H:%M") if expires_at else "Бессрочно",
            "days_left": days_left,
            "sub_url": display_sub_url,
            "channel_url": settings.channel_url,
            "support_url": settings.support_chat_url,
        },
    )
