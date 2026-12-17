"""VelTon VPN — Platega payment provider (RUB / SBP)."""

import asyncio
from typing import Any, Dict, Optional

import aiohttp
from loguru import logger

from bot.services.transport import checked_url
from bot.config import PLANS, settings
from bot.database import crud
from bot.services.activation import (
    ActivationResult,
    activate_subscription,
    format_activation_message,
)
from bot.utils.notify import notify_admins, send_message


class PlategaError(Exception):
    """Raised when Platega rejects a request or returns an invalid response."""


# Once one of these statuses is stored, the subscription has already been
# delivered. Returning to PAID from DISPUTED/CHARGEBACKED is a provider status
# update, not a second payment.
FULFILLED_STATUSES = {"paid", "disputed", "chargebacked"}


class PlategaService:
    """Minimal Platega API client for SBP payments and callbacks."""

    def __init__(self) -> None:
        self.merchant_id = settings.platega_merchant_id.strip()
        self.secret = settings.platega_secret.strip()
        self.base_url = checked_url(settings.platega_base_url.rstrip("/"))

    @property
    def enabled(self) -> bool:
        return bool(self.merchant_id and self.secret)

    def _headers(self) -> Dict[str, str]:
        return {
            "X-MerchantId": self.merchant_id,
            "X-Secret": self.secret,
            "Content-Type": "application/json",
        }

    async def _request(
        self,
        method: str,
        endpoint: str,
        json_data: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not self.enabled:
            raise PlategaError("Platega не настроена: проверь PLATEGA_MERCHANT_ID и PLATEGA_SECRET")

        url = f"{self.base_url}{endpoint}"
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.request(
                method,
                url,
                headers=self._headers(),
                json=json_data,
                allow_redirects=False,
            ) as resp:
                raw = await resp.text()
                try:
                    data = await resp.json(content_type=None)
                except Exception:
                    data = {}

                if resp.status >= 300:
                    trace_id = (data or {}).get("traceId") if isinstance(data, dict) else None
                    logger.error(
                        f"Platega API error {resp.status} on {method} {endpoint}: "
                        f"{raw[:500]} (traceId={trace_id})"
                    )
                    message = ""
                    if isinstance(data, dict):
                        message = data.get("message") or data.get("code") or ""
                    raise PlategaError(
                        f"Platega API {resp.status}: {message or raw[:200]}"
                    )

                if not isinstance(data, dict):
                    raise PlategaError("Platega вернула неожиданный ответ")
                return data

    async def create_payment(
        self,
        telegram_id: int,
        plan_key: str,
        tg_username: Optional[str] = None,
        payment_method: Optional[int] = None,
        use_bonus: bool = False,
    ) -> Dict[str, Any]:
        """Create a Platega payment and return its payment URL."""
        if plan_key not in PLANS:
            raise PlategaError("Неизвестный тариф")

        plan = PLANS[plan_key]
        plan_rub = int(plan["rub"])
        bonus_to_spend = 0
        if use_bonus:
            balance = await crud.get_bonus_balance(telegram_id)
            candidate = min(balance, max(0, plan_rub - 1))
            if candidate > 0:
                bonus_to_spend = candidate

        final_rub = plan_rub - bonus_to_spend
        method_code = payment_method or settings.platega_sbp_method
        method_name = "platega_sbp" if method_code == 2 else f"platega_{method_code}"

        try:
            payment = await crud.create_payment(
                telegram_id=telegram_id,
                plan_key=plan_key,
                method=method_name,
                amount=float(final_rub),
                currency="RUB",
                bonus_spent=bonus_to_spend,
            )
        except crud.InsufficientBonus as exc:
            raise PlategaError("Баланс изменился. Повторите оплату.") from exc

        base_url = settings.site_domain.rstrip("/")
        payload = f"{payment.id}:{telegram_id}:{plan_key}"
        body = {
            "paymentMethod": method_code,
            "paymentDetails": {
                "amount": final_rub,
                "currency": "RUB",
            },
            "description": f"VelTon VPN — {plan['name']}",
            "return": f"{base_url}/payment/success?payment_id={payment.id}",
            "failedUrl": f"{base_url}/payment/fail?payment_id={payment.id}",
            "payload": payload,
            "orderId": str(payment.id),
            "metadata": {
                "user_email": f"{telegram_id}@telegram.org",
                "userId": str(telegram_id),
                "userName": f"@{tg_username}" if tg_username else str(telegram_id),
            },
        }

        try:
            data = await self._request("POST", "/transaction/process", body)
        except Exception:
            await crud.update_payment_status(payment.id, status="failed")
            await crud.refund_payment_bonus(payment.id)
            raise

        transaction_id = data.get("transactionId") or data.get("id")
        pay_url = data.get("redirect") or data.get("url")
        if not transaction_id or not pay_url:
            await crud.update_payment_status(payment.id, status="failed")
            await crud.refund_payment_bonus(payment.id)
            raise PlategaError("Platega не вернула ссылку на оплату")

        await crud.update_payment_external_id(payment.id, str(transaction_id))

        logger.info(
            f"Created Platega payment {payment.id} (tx {transaction_id}) "
            f"for user {telegram_id}, plan {plan_key}, {final_rub} RUB "
            f"(bonus_spent={bonus_to_spend})"
        )
        return {
            "payment_id": payment.id,
            "transaction_id": str(transaction_id),
            "pay_url": str(pay_url),
            "amount": final_rub,
            "bonus_spent": bonus_to_spend,
            "currency": "RUB",
            "expires_in": data.get("expiresIn") or "00:15:00",
        }

    async def get_transaction(self, transaction_id: str) -> Dict[str, Any]:
        """Fetch a transaction by its Platega id."""
        return await self._request("GET", f"/transaction/{transaction_id}")

    async def confirm_payment(
        self,
        payment_id: int,
        transaction_id: Optional[str] = None,
    ) -> Optional[ActivationResult]:
        """Activate a paid order exactly once.

        Returns the activation details, or None if the payment was already
        processed or is being activated by another worker. The asyncio lock
        serializes checks inside one process, and the database claim protects
        the web callback and the bot's manual check from racing each other.
        """
        lock = _payment_lock(payment_id)
        async with lock:
            payment = await crud.get_payment_by_id(payment_id)
            if not payment:
                raise PlategaError(f"Платёж #{payment_id} не найден")
            if payment.status in FULFILLED_STATUSES:
                if payment.status != "paid":
                    await crud.update_payment_status(
                        payment.id,
                        status="paid",
                        telegram_charge_id=transaction_id or payment.external_id,
                    )
                logger.info(f"Platega payment {payment_id} already processed")
                return None

            claimed = await crud.claim_payment_for_activation(
                payment_id, charge_id=transaction_id or payment.external_id
            )
            if not claimed:
                payment = await crud.get_payment_by_id(payment_id)
                if not payment:
                    raise PlategaError(f"Платёж #{payment_id} не найден")
                if payment.status in FULFILLED_STATUSES:
                    if payment.status != "paid":
                        await crud.update_payment_status(
                            payment.id,
                            status="paid",
                            telegram_charge_id=transaction_id or payment.external_id,
                        )
                    logger.info(f"Platega payment {payment_id} already processed")
                    return None
                if payment.status == "processing":
                    logger.info(
                        f"Platega payment {payment_id} is being activated by another worker"
                    )
                    return None
                raise PlategaError(
                    f"Платёж #{payment_id} нельзя активировать в статусе {payment.status}"
                )

            try:
                user = await crud.get_user(payment.telegram_id)
                tg_username = user.username if user else None
                result = await activate_subscription(
                    telegram_id=payment.telegram_id,
                    plan_key=payment.plan_key,
                    tg_username=tg_username,
                    payment_id=payment.id,
                )
            except Exception as exc:
                logger.exception(f"Platega activation failed for payment {payment_id}: {exc}")
                await notify_admins(
                    "⚠️ <b>Platega: ошибка активации</b>\n\n"
                    f"Платёж: <code>#{payment_id}</code>\n"
                    f"Telegram ID: <code>{payment.telegram_id}</code>\n"
                    f"Тариф: {payment.plan_key}\n"
                    f"Сумма: {payment.amount:.0f} ₽\n\n"
                    f"Ошибка: <code>{str(exc)[:300]}</code>\n\n"
                    "Оплата прошла, но подписку нужно выдать вручную."
                )
                raise

            await crud.update_payment_status(
                payment.id,
                status="paid",
                telegram_charge_id=transaction_id or payment.external_id,
            )
            await self._notify_user(payment.telegram_id, result)
            logger.info(
                f"Platega payment {payment_id} confirmed: "
                f"{'created' if result.created else 'extended'} "
                f"for user {payment.telegram_id}"
            )
            return result

    async def apply_status(
        self,
        payment_id: int,
        status: str,
        transaction_id: Optional[str] = None,
    ) -> None:
        """Apply a provider status to the local payment record."""
        status = (status or "").upper()
        payment = await crud.get_payment_by_id(payment_id)
        if not payment:
            logger.warning(f"Platega status {status}: payment #{payment_id} not found")
            return

        if status == "CONFIRMED":
            await self.confirm_payment(payment_id, transaction_id)
            return

        if status == "CANCELED":
            if payment.status in FULFILLED_STATUSES or payment.status == "processing":
                logger.warning(f"Platega payment {payment_id} already paid, ignoring CANCELED")
                return
            await crud.update_payment_status(payment_id, status="canceled")
            await crud.refund_payment_bonus(payment_id)
            return

        if status == "CHARGEBACKED":
            await crud.update_payment_status(payment_id, status="chargebacked")
            await notify_admins(
                "⚠️ <b>Platega: чарджбэк</b>\n\n"
                f"Платёж: <code>#{payment_id}</code>\n"
                f"Telegram ID: <code>{payment.telegram_id}</code>\n"
                f"Сумма: {payment.amount:.0f} ₽\n"
                f"Транзакция: <code>{transaction_id or payment.external_id}</code>\n\n"
                "Проверь платёж в личном кабинете Platega."
            )
            return

        if status == "DISPUTED":
            await crud.update_payment_status(payment_id, status="disputed")
            await notify_admins(
                "⚠️ <b>Platega: платёж на проверке (DISPUTED)</b>\n\n"
                f"Платёж: <code>#{payment_id}</code>\n"
                f"Telegram ID: <code>{payment.telegram_id}</code>\n"
                f"Сумма: {payment.amount:.0f} ₽\n"
                f"Транзакция: <code>{transaction_id or payment.external_id}</code>\n\n"
                "Подписка оставлена активной. Проверь детали в кабинете Platega."
            )
            return

        if status == "PARTIALLY_REFUNDED":
            # The user keeps access; the payment stays in history as paid.
            await notify_admins(
                "ℹ️ <b>Platega: частичный возврат</b>\n\n"
                f"Платёж: <code>#{payment_id}</code>\n"
                f"Telegram ID: <code>{payment.telegram_id}</code>\n"
                f"Сумма: {payment.amount:.0f} ₽\n"
                f"Транзакция: <code>{transaction_id or payment.external_id}</code>"
            )
            return

        logger.info(f"Platega payment {payment_id}: unhandled status {status}")

    async def _notify_user(self, telegram_id: int, result: ActivationResult) -> None:
        base_url = settings.site_domain.rstrip("/")
        reply_markup = {
            "inline_keyboard": [
                [
                    {
                        "text": "👤 Открыть кабинет",
                        "web_app": {"url": f"{base_url}/app"},
                    }
                ],
                [
                    {
                        "text": "📱 Инструкция",
                        "callback_data": "howto",
                    }
                ],
            ]
        }
        await send_message(
            telegram_id,
            format_activation_message(result),
            reply_markup=reply_markup,
        )


_payment_locks: Dict[int, asyncio.Lock] = {}


def _payment_lock(payment_id: int) -> asyncio.Lock:
    lock = _payment_locks.get(payment_id)
    if lock is None:
        lock = asyncio.Lock()
        _payment_locks[payment_id] = lock
    return lock


def parse_payment_id(payload: str) -> Optional[int]:
    """Extract our payment id from the payload sent to Platega."""
    if not payload:
        return None
    first = payload.split(":", 1)[0].strip()
    try:
        return int(first)
    except ValueError:
        return None


def amount_covers_payment(paid: Any, expected: Any) -> bool:
    """Check that the received amount covers the order.

    Platega charges its SBP fee on top of the order amount and reports the
    gross amount in both the transaction and the callback (for example, 5.40
    for a 5.00 order). An exact match would therefore reject every real SBP
    payment, so overpayment is accepted and only underpayment is treated as
    suspicious. One kopeck of slack absorbs provider/float rounding.
    """
    try:
        paid_value = float(paid)
        expected_value = float(expected)
    except (TypeError, ValueError):
        return False
    return paid_value + 0.01 >= expected_value


def transaction_matches_payment(payment: Any, data: Dict[str, Any]) -> bool:
    """Check that a transaction fetched by id really belongs to this payment.

    The transaction id always comes from our database, but validating the
    payload/amount/currency adds a second line of defence against a wrong id
    or a provider mix-up.
    """
    expected_payload = f"{payment.id}:{payment.telegram_id}:{payment.plan_key}"
    payload = str(data.get("payload") or "")
    if payload and payload != expected_payload:
        return False

    details = data.get("paymentDetails") or {}
    amount = data.get("amount")
    currency = data.get("currency")
    if isinstance(details, dict):
        if amount is None:
            amount = details.get("amount")
        if not currency:
            currency = details.get("currency")
    if amount is None:
        amount = data.get("paidAmount")

    if amount is not None:
        if not amount_covers_payment(amount, payment.amount):
            return False

    if currency and str(currency).upper() != payment.currency.upper():
        return False

    return True


platega = PlategaService()
