"""VelTon — Telegram Mini App API routes."""

import asyncio
from datetime import datetime, timezone
import hashlib
import hmac
import json
import math
import time
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qsl, quote

import aiohttp
from fastapi import APIRouter, Depends, Header, HTTPException, status
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field

from bot.config import PLANS, build_miniapp_plans_payload, get_plan_name, settings
from bot.database import crud
from bot.services import devices
from bot.services.activation import activate_subscription
from bot.services.promos import PromoError, redeem_promo
from bot.services.marzban import marzban
from bot.services.traffic import usage_history
from bot.services.payment import cryptobot, invoice_matches_payment
from bot.services.platega import platega, transaction_matches_payment
from bot.utils.bot_info import get_bot_username
from bot.utils.helpers import format_subscription_url, parse_subscription_query

router = APIRouter(prefix="/api/miniapp", tags=["miniapp"])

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


class CreatePaymentRequest(BaseModel):
    plan_key: str
    method: str  # "sbp", "card", "stars", "cryptobot", "bonus"
    use_bonus: bool = False


class CheckCryptoRequest(BaseModel):
    payment_id: int
    invoice_id: Optional[str] = None
    plan_key: Optional[str] = None


class CheckPlategaRequest(BaseModel):
    payment_id: int


class PromoRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str = Field(min_length=1, max_length=50)


class DeviceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str | None = Field(default=None, min_length=1, max_length=40)
    blocked: bool | None = None


INIT_DATA_MAX_AGE_SECONDS = 86400  # 24 hours
INIT_DATA_MAX_FUTURE_SKEW_SECONDS = 300


def verify_telegram_init_data(
    x_telegram_init_data: str = Header(default="", alias="X-Telegram-Init-Data"),
) -> Dict[str, Any]:
    """Проверка подписи и свежести Telegram WebApp initData через BOT_TOKEN."""
    if not x_telegram_init_data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Откройте приложение внутри Telegram",
        )

    if not settings.bot_token:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="BOT_TOKEN не задан в .env",
        )

    parsed = dict(parse_qsl(x_telegram_init_data, keep_blank_values=True))
    received_hash = parsed.pop("hash", None)
    if not received_hash:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Отсутствует подпись Telegram",
        )

    data_check_string = "\n".join(
        f"{k}={v}" for k, v in sorted(parsed.items())
    )
    secret_key = hmac.new(
        b"WebAppData",
        settings.bot_token.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    calculated_hash = hmac.new(
        secret_key,
        data_check_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(calculated_hash, received_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверная подпись Telegram",
        )

    try:
        auth_date = int(parsed.get("auth_date") or 0)
    except (TypeError, ValueError):
        auth_date = 0

    now = time.time()
    if (
        auth_date <= 0
        or auth_date > now + INIT_DATA_MAX_FUTURE_SKEW_SECONDS
        or (now - auth_date) > INIT_DATA_MAX_AGE_SECONDS
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Сессия Telegram устарела, откройте приложение заново",
        )

    user_raw = parsed.get("user")
    if not user_raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Данные пользователя не найдены",
        )

    try:
        return json.loads(user_raw)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ошибка чтения данных пользователя",
        )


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


async def _activate_subscription_from_miniapp(
    telegram_id: int,
    plan_key: str,
    tg_username: Optional[str] = None,
    payment_id: Optional[int] = None,
) -> None:
    """Создать или продлить подписку в Marzban и БД после оплаты из Mini App."""
    await activate_subscription(
        telegram_id=telegram_id,
        plan_key=plan_key,
        tg_username=tg_username,
        payment_id=payment_id,
    )


_promo_attempts: dict[int, list[float]] = {}


@router.post("/promo")
async def apply_promo(req: PromoRequest, tg_user: dict = Depends(verify_telegram_init_data)):
    telegram_id = int(tg_user["id"])
    now = time.monotonic()
    attempts = [t for t in _promo_attempts.get(telegram_id, []) if now - t < 60]
    if len(attempts) >= 8:
        raise HTTPException(429, "Слишком много попыток. Попробуйте через минуту.")
    if len(_promo_attempts) >= 2048:
        for key in list(_promo_attempts):
            if now - _promo_attempts[key][-1] >= 60:
                del _promo_attempts[key]
    _promo_attempts[telegram_id] = [*attempts, now]
    try:
        result = await redeem_promo(req.code, telegram_id, tg_user.get("username"))
    except PromoError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        logger.exception("Mini App promo activation failed for {}", telegram_id)
        raise HTTPException(502, "Не удалось активировать промокод. Обратитесь в поддержку.") from exc
    return {"days": result.days, "expiresAt": result.expires_at.strftime("%d.%m.%Y")}


async def device_subscription(tg_user: dict = Depends(verify_telegram_init_data)):
    sub = await crud.get_active_subscription(int(tg_user["id"]))
    if not sub or (sub.expires_at and sub.expires_at <= datetime.utcnow()):
        raise HTTPException(404, "Активная подписка не найдена")
    return sub.id


@router.get("/devices")
async def get_devices(sub_id: int = Depends(device_subscription)):
    return await devices.list_devices(sub_id)


@router.patch("/devices/{device_id}")
async def edit_device(device_id: int, req: DeviceUpdate, sub_id: int = Depends(device_subscription)):
    changes = req.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(400, "Нет изменений")
    if not await devices.change_device(sub_id, device_id, changes):
        raise HTTPException(404, "Устройство не найдено")
    return await devices.list_devices(sub_id)


@router.delete("/devices/{device_id}")
async def forget_device(device_id: int, sub_id: int = Depends(device_subscription)):
    if not await devices.change_device(sub_id, device_id, None):
        raise HTTPException(404, "Устройство не найдено")
    return await devices.list_devices(sub_id)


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


@router.post("/pay")
async def create_miniapp_payment(
    req: CreatePaymentRequest,
    tg_user: Dict[str, Any] = Depends(verify_telegram_init_data),
):
    """Создать платёж из Telegram Mini App."""
    if req.plan_key not in PLANS:
        raise HTTPException(status_code=400, detail="Неизвестный тариф")

    tg_id = int(tg_user["id"])
    plan = PLANS[req.plan_key]
    existing_sub = await crud.get_active_subscription(tg_id)
    action = "extend" if existing_sub else "buy"

    # 0. Полная оплата бонусами (100%)
    if req.method == "bonus":
        price_rub = int(plan["rub"])
        try:
            payment = await crud.create_payment(
                telegram_id=tg_id,
                plan_key=req.plan_key,
                method="bonus",
                amount=0.0,
                currency="RUB",
                bonus_spent=price_rub,
                status="processing",
            )
        except crud.InsufficientBonus:
            raise HTTPException(
                status_code=400,
                detail="Недостаточно бонусов для полной оплаты тарифа",
            )
        try:
            await activate_subscription(
                telegram_id=tg_id,
                plan_key=req.plan_key,
                tg_username=tg_user.get("username"),
                payment_id=payment.id,
            )
            await crud.update_payment_status(payment.id, status="paid")
        except Exception as exc:
            logger.exception(f"Miniapp bonus activation failed for user {tg_id}: {exc}")
            raise HTTPException(
                status_code=500,
                detail="Активация задерживается. Повторная попытка пройдёт автоматически.",
            ) from exc

        return {
            "mode": "bonus",
            "payment_id": payment.id,
            "message": f"Подписка оплачена бонусами ({price_rub} б.)!",
        }

    # 1. Telegram Stars (открывается прямо поверх Mini App)
    if req.method == "stars":
        payment = await crud.create_payment(
            telegram_id=tg_id,
            plan_key=req.plan_key,
            method="stars",
            amount=plan["stars"],
            currency="XTR",
        )
        api_url = f"https://api.telegram.org/bot{settings.bot_token}/createInvoiceLink"
        payload = {
            "title": f"VelTon — {plan['name']}",
            "description": f"Подписка VelTon на {plan['name']}. 500 GB/мес, до 3 устройств.",
            "payload": f"{payment.id}:{action}:{req.plan_key}",
            "provider_token": "",
            "currency": "XTR",
            "prices": [{"label": plan["name"], "amount": int(plan["stars"])}],
        }
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(api_url, json=payload) as resp:
                data = await resp.json()
                if not data.get("ok"):
                    logger.error(f"Telegram Stars invoice error: {data.get('description')}")
                    raise HTTPException(
                        status_code=502,
                        detail="Не удалось создать счёт Telegram Stars. Попробуй позже.",
                    )
                return {
                    "mode": "invoice",
                    "url": data["result"],
                    "payment_id": payment.id,
                }

    # 2. CryptoBot (USDT)
    if req.method == "cryptobot":
        invoice = await cryptobot.create_invoice(
            telegram_id=tg_id,
            plan_key=req.plan_key,
        )
        return {
            "mode": "crypto",
            "url": invoice["pay_url"],
            "invoice_id": str(invoice["invoice_id"]),
            "payment_id": invoice["payment_id"],
            "plan_key": req.plan_key,
        }

    # 3. СБП через Platega
    if req.method == "sbp":
        if not platega.enabled:
            raise HTTPException(
                status_code=501,
                detail="Оплата через СБП временно недоступна. Используй Stars или CryptoBot.",
            )

        try:
            result = await platega.create_payment(
                telegram_id=tg_id,
                plan_key=req.plan_key,
                tg_username=tg_user.get("username"),
                use_bonus=req.use_bonus,
            )
        except Exception as exc:
            logger.error(f"Miniapp Platega create_payment error for user {tg_id}: {exc}")
            raise HTTPException(
                status_code=502,
                detail="Не удалось создать платёж СБП. Попробуй позже.",
            ) from exc

        return {
            "mode": "sbp",
            "url": result["pay_url"],
            "payment_id": result["payment_id"],
            "plan_key": req.plan_key,
            "expires_in": result["expires_in"],
        }

    # 4. Оплата банковской картой РФ (Platega: карты пока не подключены)
    if req.method == "card":
        raise HTTPException(
            status_code=501,
            detail="Оплата картой пока недоступна. Используй СБП, Stars или CryptoBot.",
        )

    raise HTTPException(status_code=400, detail="Неизвестный способ оплаты")


@router.post("/check-crypto")
async def check_miniapp_crypto_payment(
    req: CheckCryptoRequest,
    tg_user: Dict[str, Any] = Depends(verify_telegram_init_data),
):
    """Проверить статус счёта CryptoBot и активировать подписку."""
    tg_id = int(tg_user["id"])
    payment = await crud.get_payment_by_id(req.payment_id)

    if not payment or payment.telegram_id != tg_id:
        raise HTTPException(status_code=404, detail="Платёж не найден")

    if payment.method != "cryptobot":
        raise HTTPException(status_code=400, detail="Неверный способ оплаты")

    if payment.status == "paid":
        return {"paid": True, "message": "Подписка уже активирована"}

    if not payment.external_id:
        raise HTTPException(status_code=400, detail="У платежа нет ID счёта")

    if req.invoice_id and req.invoice_id.strip() != str(payment.external_id):
        raise HTTPException(status_code=400, detail="Счёт не соответствует платежу")

    if req.plan_key and req.plan_key != payment.plan_key:
        raise HTTPException(status_code=400, detail="Тариф не соответствует платежу")

    try:
        invoice = await cryptobot.check_invoice(str(payment.external_id))
    except Exception as exc:
        logger.error(f"Miniapp CryptoBot check_invoice error for payment {payment.id}: {exc}")
        raise HTTPException(
            status_code=502,
            detail="Не удалось проверить платёж. Попробуй позже.",
        ) from exc

    if invoice.get("status") != "paid":
        return {"paid": False, "message": "Оплата ещё не поступила. Попробуй через несколько секунд."}

    if not invoice_matches_payment(payment, invoice):
        logger.error(
            f"Miniapp CryptoBot invoice {payment.external_id} mismatch for payment #{payment.id}"
        )
        raise HTTPException(
            status_code=409,
            detail="Данные платежа не совпадают. Обратись в поддержку.",
        )

    claimed = await crud.claim_payment_for_activation(payment.id)
    if not claimed:
        latest = await crud.get_payment_by_id(payment.id)
        if latest and latest.status == "paid":
            return {"paid": True, "message": "Подписка уже активирована"}
        return {
            "paid": False,
            "message": "Платёж уже обрабатывается. Подожди несколько секунд.",
        }

    try:
        await _activate_subscription_from_miniapp(
            telegram_id=tg_id,
            plan_key=payment.plan_key,
            tg_username=tg_user.get("username"),
            payment_id=payment.id,
        )
    except Exception as exc:
        logger.exception(f"Miniapp CryptoBot activation failed for payment {payment.id}: {exc}")
        raise HTTPException(
            status_code=500,
            detail="Ошибка активации подписки. Обратись в поддержку.",
        ) from exc

    await crud.update_payment_status(payment.id, status="paid")
    return {"paid": True, "message": "Оплата подтверждена! Подписка активна."}


@router.post("/check-platega")
async def check_miniapp_platega_payment(
    req: CheckPlategaRequest,
    tg_user: Dict[str, Any] = Depends(verify_telegram_init_data),
):
    """Проверить статус платежа Platega, если колбэк задержался."""
    tg_id = int(tg_user["id"])
    payment = await crud.get_payment_by_id(req.payment_id)

    if not payment or payment.telegram_id != tg_id:
        raise HTTPException(status_code=404, detail="Платёж не найден")

    if not (payment.method or "").startswith("platega"):
        raise HTTPException(status_code=400, detail="Неверный способ оплаты")

    if payment.status == "paid":
        return {"paid": True, "message": "Подписка уже активирована"}

    transaction_id = payment.external_id
    if not transaction_id:
        raise HTTPException(status_code=400, detail="У платежа нет ID транзакции")

    try:
        data = await platega.get_transaction(transaction_id)
    except Exception as exc:
        logger.error(f"Miniapp Platega get_transaction error for payment {payment.id}: {exc}")
        raise HTTPException(
            status_code=502,
            detail="Не удалось проверить платёж. Попробуй позже.",
        ) from exc

    status = str(data.get("status") or "").upper()

    if status == "CONFIRMED":
        if not transaction_matches_payment(payment, data):
            raise HTTPException(
                status_code=409,
                detail="Данные платежа не совпадают. Обратись в поддержку.",
            )
        await platega.apply_status(payment.id, status, transaction_id)
        return {"paid": True, "message": "Оплата подтверждена! Подписка активна."}

    if status in ("CANCELED", "EXPIRED", "FAILED"):
        await crud.update_payment_status(payment.id, status="canceled")
        await crud.refund_payment_bonus(payment.id)
        return {"paid": False, "message": "Платёж отменён или истёк. Попробуй снова."}

    return {
        "paid": False,
        "message": "Оплата ещё не поступила. Подожди немного и проверь снова.",
    }
