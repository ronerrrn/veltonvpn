"""Profile and payment history."""

import asyncio
from collections import OrderedDict
from datetime import datetime, timezone
import math
from time import monotonic
from typing import Any, Dict, List
from urllib.parse import quote

from fastapi import APIRouter, Depends, Response

from bot.config import DEVICE_LIMIT, TRAFFIC_PACKS, build_miniapp_plans_payload, get_plan_name, settings
from bot.database import crud
from bot.services.marzban import marzban
from bot.services.traffic import usage_history
from bot.utils.bot_info import get_bot_username
from bot.utils.helpers import format_subscription_url, parse_subscription_query
from .mini_auth import verify_telegram_init_data

router = APIRouter()

METHOD_LABELS = {
    "promo": "Промокод",
    "stars": "Telegram Stars",
    "cryptobot": "CryptoBot",
    "crypto": "Криптовалюта",
    "sbp": "СБП",
    "platega_sbp": "СБП",
    "bonus": "Бонусы",
    "card": "Банковская карта",
    "rub": "СБП / Карта",
}


def _format_amount(amount: float, currency: str) -> str:
    cur = (currency or "").upper()

    def short_number(value: float) -> str:
        text = f"{value:,.2f}".rstrip("0").rstrip(".")
        return text.replace(",", " ")

    if cur == "RUB":
        return f"{short_number(amount)} ₽"
    if cur in ("XTR", "STARS"):
        return f"{short_number(amount)} ★"
    if cur in ("USD", "USDT"):
        return f"${amount:.2f}"
    return f"{short_number(amount)} {cur}".strip()


def _miniapp_url(sub, marzban_user: dict | None) -> str:
    raw = ((marzban_user or {}).get("subscription_url") or sub.subscription_url or "").strip()
    parsed = parse_subscription_query(raw)
    if not parsed or parsed.token_or_user.lower() == sub.marzban_username.lower():
        return ""
    # Route standard token links through the site so refreshes reach the device list.
    if settings.use_site_subscription and settings.site_domain and parsed.path_prefix == "/sub":
        return f"{settings.site_domain.rstrip('/')}/sub/{quote(parsed.token_or_user, safe='')}"
    return format_subscription_url(raw)


# Only the read-only Mini App view uses this cache. Payments and key delivery
# keep their own live checks. A local renewal or key change creates a new key.
_PANEL_TIMEOUT = 3.0
_FRESH_SECONDS = 10
_MAX_AGE = 30
_panel_cache: OrderedDict[tuple, tuple[float, dict]] = OrderedDict()
_panel_requests: dict[tuple, asyncio.Task] = {}


async def _refresh_panel(key, username):
    try:
        try:
            result = await asyncio.wait_for(marzban.get_user(username), _PANEL_TIMEOUT)
        except Exception:
            return None
        if not isinstance(result, dict) or not result:
            return None
        snapshot = {field: result.get(field) for field in (
            "used_traffic", "data_limit", "expire", "status", "subscription_url"
        )}
        _panel_cache[key] = (monotonic(), snapshot)
        _panel_cache.move_to_end(key)
        if len(_panel_cache) > 512:
            _panel_cache.popitem(last=False)
        return snapshot
    finally:
        _panel_requests.pop(key, None)


async def _panel_user(sub):
    if not sub:
        return None, "skip"
    key = (
        sub.telegram_id, sub.id, sub.marzban_username, sub.updated_at, sub.status,
        sub.expires_at, sub.traffic_limit_bytes, sub.subscription_url, sub.plan_key,
    )
    cached = _panel_cache.get(key)
    age = monotonic() - cached[0] if cached else float("inf")
    if age < _FRESH_SECONDS:
        return cached[1], "hit"
    if key not in _panel_requests:
        _panel_requests[key] = asyncio.create_task(_refresh_panel(key, sub.marzban_username))
    if age < _MAX_AGE:
        return cached[1], "stale"
    result = await asyncio.shield(_panel_requests[key])
    return result, "miss" if result else "fallback"


async def close_profile_cache():
    tasks = list(_panel_requests.values())
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    _panel_requests.clear()
    _panel_cache.clear()


async def _advertiser_data(tg_id, enabled):
    if not enabled:
        return {}, 0, {}, {}, {}, []
    earned, payers = await asyncio.gather(
        crud.get_advertiser_totals(tg_id), crud.count_advertiser_payers(tg_id)
    )
    if not settings.advertiser_payouts_enabled:
        return earned, payers, {}, {}, {}, []
    pending, paid, payouts = await asyncio.gather(
        crud.get_advertiser_payout_totals(tg_id, statuses=["pending"]),
        crud.get_advertiser_payout_totals(tg_id, statuses=["paid"]),
        crud.get_advertiser_payouts(tg_id, limit=20),
    )
    reserved = {cur: pending.get(cur, 0) + paid.get(cur, 0) for cur in earned}
    return earned, payers, pending, paid, crud.available_totals(earned, reserved), payouts


@router.get("/me")
async def get_miniapp_profile(
    tg_user: Dict[str, Any] = Depends(verify_telegram_init_data),
    response: Response = None,
):
    """Профиль, активная подписка, трафик Marzban, рефералка и история платежей."""
    tg_id = int(tg_user["id"])
    username = tg_user.get("username")
    first_name = tg_user.get("first_name") or "Пользователь"
    last_name = tg_user.get("last_name")

    user = await crud.get_or_create_user(
        telegram_id=tg_id,
        username=username,
        first_name=first_name,
        last_name=last_name,
        language_code=tg_user.get("language_code") or "ru",
        eligible_for_trial=True,
    )

    bot_username = await get_bot_username(background=True)
    bonus_balance = int(user.bonus_balance or 0)
    is_advertiser = bool(user.is_advertiser)
    sub = await crud.get_active_subscription(tg_id, include_limited=True)

    async def panel_lookup():
        started = monotonic()
        result, source = await _panel_user(sub)
        if response is not None:
            duration = (monotonic() - started) * 1000
            response.headers["Server-Timing"] = f'panel;dur={duration:.1f};desc="{source}"'
        return result

    marzban_user, counts, raw_payments, advertiser = await asyncio.gather(
        panel_lookup(),
        crud.referral_counts(tg_id),
        crud.get_payments(tg_id, status="paid", limit=20),
        _advertiser_data(tg_id, is_advertiser),
    )
    referrals_count, rewarded_referrals = counts
    (
        advertiser_totals, advertiser_payers, advertiser_pending,
        advertiser_paid, advertiser_available, payouts,
    ) = advertiser

    sub_payload: Dict[str, Any] = {
        "isActive": False,
        "daysLeft": 0,
        "expiresAt": "",
        "planName": "Нет тарифа",
        "devicesLimit": DEVICE_LIMIT,
        "usedGb": 0,
        "limitGb": settings.default_traffic_limit_gb,
        "subUrl": "",
    }

    if sub:
        used_bytes = 0
        limit_bytes = sub.traffic_limit_bytes or (
            settings.default_traffic_limit_gb * 1024**3
        )
        expires_at = sub.expires_at

        if marzban_user:
            used_bytes = marzban_user.get("used_traffic", 0) or 0
            if marzban_user.get("data_limit"):
                limit_bytes = marzban_user["data_limit"]
            if marzban_user.get("expire"):
                expires_at = datetime.fromtimestamp(
                    marzban_user["expire"], timezone.utc
                ).replace(tzinfo=None)

        now = datetime.utcnow()
        days_left = max(0, (expires_at - now).days) if expires_at else 0
        if sub.plan_key == "trial" and days_left:
            days_left = math.ceil((expires_at - now).total_seconds() / 86400)
        live_status = (marzban_user or {}).get("status") or sub.status
        is_active = live_status in {"active", "on_hold"} and (expires_at is None or expires_at > now)
        sub_url = _miniapp_url(sub, marzban_user) if is_active else ""

        sub_payload = {
            "isActive": is_active,
            "canTopUp": bool(
                live_status in {"active", "limited"} and not user.is_blocked
                and (expires_at is None or expires_at > now)
                and sub.traffic_limit_bytes and (not marzban_user or marzban_user.get("data_limit"))
            ),
            "daysLeft": days_left,
            "expiresAt": expires_at.strftime("%d.%m.%Y") if expires_at else "Бессрочно",
            "planName": get_plan_name(sub.plan_key),
            "devicesLimit": DEVICE_LIMIT,
            "usedGb": round(used_bytes / (1024**3), 2),
            "limitGb": max(1, round(limit_bytes / (1024**3))),
            "subUrl": sub_url,
            "history": await usage_history(
                sub.id, (marzban_user or {}).get("used_traffic"), limit_bytes
            ),
            "usageAvailable": (marzban_user or {}).get("used_traffic") is not None,
        }

    payments_payload: List[Dict[str, str]] = []
    for p in raw_payments:
        plan_name = get_plan_name(p.plan_key)
        title = plan_name if p.plan_key in TRAFFIC_PACKS else f"Тариф «{plan_name}»"
        amount = "Бесплатно" if p.method == "promo" else _format_amount(p.amount, p.currency)
        if p.bonus_spent:
            amount = (f"{amount} + " if p.amount else "") + f"{p.bonus_spent} б."
        payments_payload.append(
            {
                "title": "Активация промокода" if p.plan_key == "promo" else title,
                "date": p.created_at.strftime("%d.%m.%Y") if p.created_at else "—",
                "method": METHOD_LABELS.get(p.method, p.method),
                "amount": amount,
            }
        )

    plans_payload = build_miniapp_plans_payload()

    display_name = f"@{username}" if username else first_name
    ref_code = user.referral_code or str(tg_id)
    advertiser_payouts: List[Dict[str, Any]] = []
    for payout in payouts:
        advertiser_payouts.append(
            {
                "id": payout.id,
                "amount": _format_amount(payout.amount, payout.currency),
                "status": payout.status,
                "createdAt": (
                    payout.created_at.strftime("%d.%m.%Y")
                    if payout.created_at
                    else "—"
                ),
                "paidAt": (
                    payout.paid_at.strftime("%d.%m.%Y")
                    if payout.paid_at
                    else ""
                ),
            }
        )

    return {
        "user": {
            "id": tg_id,
            "isAdmin": tg_id in settings.admin_ids,
            "name": display_name,
            "avatarLetter": first_name[0].upper(),
            "referralUrl": f"https://t.me/{bot_username}?start=ref_{ref_code}",
            "referralsCount": referrals_count,
            "referralsRewarded": rewarded_referrals,
            "bonusBalance": bonus_balance,
            "isAdvertiser": is_advertiser,
            "advertiserPayers": advertiser_payers,
            "advertiserEarnings": advertiser_totals,
            "advertiserPending": advertiser_pending,
            "advertiserPaid": advertiser_paid,
            "advertiserAvailable": advertiser_available,
            "advertiserPayouts": advertiser_payouts,
            "advertiserPayoutsEnabled": settings.advertiser_payouts_enabled,
        },
        "subscription": sub_payload,
        "payments": payments_payload,
        "plans": plans_payload,
        "supportUrl": settings.support_chat_url,
    }
