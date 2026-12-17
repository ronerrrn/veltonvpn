"""VelTon VPN — Platega callbacks."""

import hmac
from typing import Any, Dict

from fastapi import APIRouter, Header, HTTPException, Request
from loguru import logger

from bot.database import crud
from bot.services.platega import (
    PlategaError,
    amount_covers_payment,
    parse_payment_id,
    platega,
)
from bot.utils.notify import notify_admins

router = APIRouter(prefix="/api/payments/platega", tags=["platega"])


def _verify_headers(merchant_id: str, secret: str) -> bool:
    if not platega.enabled:
        return False
    return hmac.compare_digest(merchant_id, platega.merchant_id) and hmac.compare_digest(
        secret, platega.secret
    )


@router.get("/callback")
async def platega_callback_info() -> Dict[str, Any]:
    """Browser-friendly check that the callback route is deployed.

    Platega itself calls this URL with POST; opening it in a browser only
    confirms that the web service is running the current code.
    """
    return {
        "status": "ok",
        "configured": platega.enabled,
        "message": "Platega callback endpoint is active. Platega must use POST.",
    }


@router.post("/callback")
async def platega_callback(
    request: Request,
    x_merchant_id: str = Header(default="", alias="X-MerchantId"),
    x_secret: str = Header(default="", alias="X-Secret"),
) -> Dict[str, bool]:
    """Receive payment status updates from Platega.

    Platega retries a failed callback three times, so the handler must be
    idempotent. A non-2xx response (or a timeout) is treated as a failure.
    """
    if not platega.enabled:
        logger.error("Platega callback received, but the integration is not configured")
        raise HTTPException(status_code=503, detail="Platega is not configured")

    if not _verify_headers(x_merchant_id, x_secret):
        logger.warning("invalid_credentials")
        raise HTTPException(status_code=403, detail="Invalid credentials")

    try:
        data: Dict[str, Any] = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="Invalid payload")

    transaction_id = str(data.get("id") or "").strip()
    status = str(data.get("status") or "").strip().upper()
    payload = str(data.get("payload") or "")

    if not transaction_id or not status:
        logger.warning("invalid_payload")
        return {"ok": True}

    payment = await crud.get_payment_by_external_id(transaction_id)
    payment_id = payment.id if payment else parse_payment_id(payload)

    if not payment_id:
        logger.warning("unknown_transaction")
        return {"ok": True}

    payment = await crud.get_payment_by_id(payment_id)
    if not payment:
        logger.bind(payment_id=payment_id).warning("unknown_payment")
        return {"ok": True}

    if payment.plan_key.startswith("traffic"):
        expected = f"{payment.id}:{payment.telegram_id}:{payment.plan_key}"
        if (not payment.method.startswith("platega_")
                or (payment.external_id and payment.external_id != transaction_id)
                or ((payload or not payment.external_id) and payload != expected)):
            raise HTTPException(409, "Transaction mismatch")

    if not payment.external_id:
        await crud.update_payment_external_id(payment.id, transaction_id)

    if status == "CONFIRMED":
        details = data.get("paymentDetails") or {}
        amount = data.get("amount")
        if amount is None and isinstance(details, dict):
            amount = details.get("amount")
        if amount is None:
            amount = data.get("paidAmount")
        currency = str(data.get("currency") or "").upper()
        if not currency and isinstance(details, dict):
            currency = str(details.get("currency") or "").upper()
        amount_matches = amount is not None and amount_covers_payment(amount, payment.amount)

        if payment.plan_key.startswith("traffic") and not currency:
            raise HTTPException(409, "Missing currency")
        if not amount_matches or (currency and currency != payment.currency.upper()):
            logger.bind(payment_id=payment.id).error("amount_mismatch")
            await notify_admins(
                "⚠️ <b>Platega: недоплата по платежу</b>\n\n"
                f"Платёж: <code>#{payment.id}</code>\n"
                f"Telegram ID: <code>{payment.telegram_id}</code>\n"
                f"Ожидалось: {payment.amount:.0f} {payment.currency}\n"
                f"Пришло: {amount} {currency or '—'}\n"
                f"Транзакция: <code>{transaction_id}</code>\n\n"
                "Заказ <b>не выполнен</b>. Проверь платёж вручную."
            )
            return {"ok": True}

    try:
        await platega.apply_status(payment.id, status, transaction_id)
    except PlategaError as exc:
        logger.bind(payment_id=payment.id).error("activation_failed")
        # Let Platega retry: the payment is paid, activation must not be lost.
        raise HTTPException(status_code=500, detail="Activation failed")
    except Exception as exc:
        logger.bind(payment_id=payment.id).exception("callback_failed")
        raise HTTPException(status_code=500, detail="Processing failed")

    return {"ok": True}
