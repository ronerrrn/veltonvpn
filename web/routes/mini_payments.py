"""Checkout and payment status."""
from typing import Any, Dict, Optional

import aiohttp
from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from pydantic import BaseModel

from bot.config import DEVICE_LIMIT, PLANS, TRAFFIC_PACKS, checkout_product, settings
from bot.database.payments import TrafficUnavailable
from bot.database import crud
from bot.services.activation import activate_subscription
from bot.services.payment import create_checkout_payment, cryptobot, invoice_matches_payment
from bot.services.platega import platega, transaction_matches_payment

from .mini_auth import verify_telegram_init_data

router = APIRouter()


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


@router.post("/pay")
async def create_miniapp_payment(
    req: CreatePaymentRequest,
    tg_user: Dict[str, Any] = Depends(verify_telegram_init_data),
):
    """Создать платёж из Telegram Mini App."""
    try:
        return await _checkout(req, tg_user)
    except TrafficUnavailable as exc:
        raise HTTPException(409, detail=str(exc)) from exc


async def _checkout(req, tg_user):
    traffic = req.plan_key in TRAFFIC_PACKS
    if not traffic and req.plan_key not in PLANS:
        raise HTTPException(status_code=400, detail="Неизвестный тариф")

    tg_id = int(tg_user["id"])
    plan = checkout_product(req.plan_key)
    if traffic:
        if req.use_bonus or req.method == "bonus":
            raise HTTPException(400, detail="Бонусами можно оплатить только подписку")
        action = "traffic"
    else:
        action = "extend" if await crud.get_active_subscription(tg_id) else "buy"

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
            logger.exception("bonus_failed")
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
        payment = await create_checkout_payment(
            telegram_id=tg_id,
            plan_key=req.plan_key,
            method="stars",
            amount=plan["stars"],
            currency="XTR",
        )
        api_url = f"https://api.telegram.org/bot{settings.bot_token}/createInvoiceLink"
        payload = {
            "title": f"VelTon — {plan['name']}",
            "description": (
                "Дополнительный трафик без продления подписки." if traffic else
                f"Подписка VelTon на {plan['name']}. 500 GB/мес, до {DEVICE_LIMIT} устройств."
            ),
            "payload": f"{payment.id}:{action}:{req.plan_key}",
            "provider_token": "",
            "currency": "XTR",
            "prices": [{"label": plan["name"], "amount": int(plan["stars"])}],
        }
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(api_url, json=payload, allow_redirects=False) as resp:
                data = await resp.json()
                if not data.get("ok"):
                    logger.error("invoice_failed")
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
        except TrafficUnavailable:
            raise
        except Exception as exc:
            logger.error("create_failed")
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
        return {"paid": True, "message": "Заказ уже выполнен"}

    if not payment.external_id:
        raise HTTPException(status_code=400, detail="У платежа нет ID счёта")

    if req.invoice_id and req.invoice_id.strip() != str(payment.external_id):
        raise HTTPException(status_code=400, detail="Счёт не соответствует платежу")

    if req.plan_key and req.plan_key != payment.plan_key:
        raise HTTPException(status_code=400, detail="Тариф не соответствует платежу")

    try:
        invoice = await cryptobot.check_invoice(str(payment.external_id))
    except Exception as exc:
        logger.bind(payment_id=payment.id).error("check_failed")
        raise HTTPException(
            status_code=502,
            detail="Не удалось проверить платёж. Попробуй позже.",
        ) from exc

    if invoice.get("status") != "paid":
        return {"paid": False, "message": "Оплата ещё не поступила. Попробуй через несколько секунд."}

    if not invoice_matches_payment(payment, invoice):
        logger.bind(payment_id=payment.id).error("invoice_mismatch")
        raise HTTPException(
            status_code=409,
            detail="Данные платежа не совпадают. Обратись в поддержку.",
        )

    claimed = await crud.claim_payment_for_activation(payment.id)
    if not claimed:
        latest = await crud.get_payment_by_id(payment.id)
        if latest and latest.status == "paid":
            return {"paid": True, "message": "Заказ уже выполнен"}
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
        logger.bind(payment_id=payment.id).exception("activation_failed")
        raise HTTPException(
            status_code=500,
            detail="Платёж получен. Обработка продолжится автоматически.",
        ) from exc

    await crud.update_payment_status(payment.id, status="paid")
    return {"paid": True, "message": "Заказ выполнен."}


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
        return {"paid": True, "message": "Заказ уже выполнен"}

    transaction_id = payment.external_id
    if not transaction_id:
        raise HTTPException(status_code=400, detail="У платежа нет ID транзакции")

    try:
        data = await platega.get_transaction(transaction_id)
    except Exception as exc:
        logger.bind(payment_id=payment.id).error("check_failed")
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
        if (await crud.get_payment_by_id(payment.id)).status != "paid":
            return {"paid": False, "message": "Заказ обрабатывается."}
        return {"paid": True, "message": "Заказ выполнен."}

    if status in ("CANCELED", "EXPIRED", "FAILED"):
        await crud.update_payment_status(payment.id, status="canceled")
        await crud.refund_payment_bonus(payment.id)
        return {"paid": False, "message": "Платёж отменён или истёк. Попробуй снова."}

    return {
        "paid": False,
        "message": "Оплата ещё не поступила. Подожди немного и проверь снова.",
    }
