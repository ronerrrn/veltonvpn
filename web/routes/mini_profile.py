"""Profile and payment history."""

import asyncio
from datetime import datetime, timezone
import math
from typing import Any, Dict, List
from urllib.parse import quote

from fastapi import APIRouter, Depends

from bot.config import PLANS, build_miniapp_plans_payload, get_plan_name, settings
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


@router.get("/me")
async def get_miniapp_profile(
    tg_user: Dict[str, Any] = Depends(verify_telegram_init_data),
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

    referrals_count = await crud.count_referrals(tg_id)
    rewarded_referrals = await crud.count_rewarded_referrals(tg_id)
    bonus_balance = await crud.get_bonus_balance(tg_id)
    sub = await crud.get_active_subscription(tg_id)

    sub_payload: Dict[str, Any] = {
        "isActive": False,
        "daysLeft": 0,
        "expiresAt": "",
        "planName": "Нет тарифа",
        "devicesLimit": 3,
        "usedGb": 0,
        "limitGb": settings.default_traffic_limit_gb,
        "subUrl": "",
    }

    if sub:
        marzban_user_res, bot_username_res = await asyncio.gather(
            marzban.get_user(sub.marzban_username),
            get_bot_username(),
            return_exceptions=True,
        )
        marzban_user = None if isinstance(marzban_user_res, Exception) else marzban_user_res
        bot_username = (
            await get_bot_username()
            if isinstance(bot_username_res, Exception)
            else bot_username_res
        )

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
            "daysLeft": days_left,
            "expiresAt": expires_at.strftime("%d.%m.%Y") if expires_at else "Бессрочно",
            "planName": get_plan_name(sub.plan_key),
            "devicesLimit": 3,
            "usedGb": round(used_bytes / (1024**3), 2),
            "limitGb": max(1, round(limit_bytes / (1024**3))),
            "subUrl": sub_url,
            "history": await usage_history(
                sub.id, (marzban_user or {}).get("used_traffic"), limit_bytes
            ),
            "usageAvailable": (marzban_user or {}).get("used_traffic") is not None,
        }

    raw_payments = await crud.get_payments(tg_id)
    payments_payload: List[Dict[str, str]] = []
    for p in raw_payments:
        if p.status != "paid":
            continue
        plan_name = PLANS.get(p.plan_key, {}).get("name", p.plan_key)
        payments_payload.append(
            {
                "title": "Активация промокода" if p.plan_key == "promo" else f"Тариф «{plan_name}»",
                "date": p.created_at.strftime("%d.%m.%Y") if p.created_at else "—",
                "method": METHOD_LABELS.get(p.method, p.method),
                "amount": "Бесплатно" if p.method == "promo" else _format_amount(p.amount, p.currency),
            }
        )
        if len(payments_payload) >= 20:
            break

    plans_payload = build_miniapp_plans_payload()

    display_name = f"@{username}" if username else first_name
    ref_code = user.referral_code or str(tg_id)
    if not sub:
        bot_username = await get_bot_username()

    is_advertiser = bool(user.is_advertiser)
    advertiser_totals = (
        await crud.get_advertiser_totals(tg_id) if is_advertiser else {}
    )
    advertiser_payers = (
        await crud.count_advertiser_payers(tg_id) if is_advertiser else 0
    )
    advertiser_pending = {}
    advertiser_paid = {}
    advertiser_available = {}
    advertiser_payouts: List[Dict[str, Any]] = []
    if is_advertiser and settings.advertiser_payouts_enabled:
        advertiser_pending = await crud.get_advertiser_payout_totals(
            tg_id, statuses=["pending"]
        )
        advertiser_paid = await crud.get_advertiser_payout_totals(
            tg_id, statuses=["paid"]
        )
        advertiser_available = await crud.get_advertiser_available_totals(tg_id)
        for payout in await crud.get_advertiser_payouts(tg_id, limit=20):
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
