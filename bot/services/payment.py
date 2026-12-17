"""VelTon VPN Bot — Payment Services.

Handles Telegram Stars and CryptoBot payments.
"""

from typing import Any, Dict, Optional

import time

import aiohttp
from loguru import logger

from bot.config import TRAFFIC_PACKS, checkout_product, settings
from bot.database.payments import TrafficUnavailable, traffic_subscription
from bot.services.marzban import marzban
from bot.database import crud
from bot.utils.bot_info import get_bot_username


# ═══════════════════════════════════════════════════════════════
#  CRYPTOBOT PAYMENT SERVICE
# ═══════════════════════════════════════════════════════════════

async def create_checkout_payment(*, telegram_id: int, plan_key: str, **kwargs):
    """Check traffic eligibility at checkout, never on the Mini App startup path."""
    if plan_key in TRAFFIC_PACKS:
        async with crud.async_session() as db:
            sub = await traffic_subscription(db, telegram_id)
        if not sub:
            raise TrafficUnavailable("Нужна действующая подписка с лимитом трафика")
        remote = await marzban.get_user(sub.marzban_username)
        if not remote or "expire" not in remote:
            raise TrafficUnavailable("Не удалось проверить подписку. Попробуй позже.")
        if (remote.get("status") not in {"active", "limited"} or not remote.get("data_limit")
                or (remote["expire"] and remote["expire"] <= time.time())):
            raise TrafficUnavailable("Для этой подписки покупка трафика недоступна")
        kwargs["traffic_subscription_id"] = sub.id
    return await crud.create_payment(telegram_id=telegram_id, plan_key=plan_key, **kwargs)


class CryptoBotService:
    """Client for CryptoBot payment API (@CryptoBot / @CryptoTestnetBot)."""

    def __init__(self) -> None:
        self.token = settings.cryptobot_token
        if settings.cryptobot_is_testnet:
            self.base_url = "https://testnet-pay.crypt.bot/api"
        else:
            self.base_url = "https://pay.crypt.bot/api"

    async def _request(
        self,
        method: str,
        endpoint: str,
        params: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        headers = {"Crypto-Pay-API-Token": self.token}
        url = f"{self.base_url}/{endpoint}"

        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.request(
                method, url, headers=headers, json=params, allow_redirects=False
            ) as resp:
                if 300 <= resp.status < 400:
                    raise RuntimeError("CryptoBot redirect refused")
                data = await resp.json()
                if not data.get("ok"):
                    logger.bind(http_status=resp.status).error("CryptoBot error")
                    raise RuntimeError(f"CryptoBot API error (HTTP {resp.status})")
                return data.get("result", {})

    async def create_invoice(
        self,
        telegram_id: int,
        plan_key: str,
    ) -> Dict[str, Any]:
        """Create a CryptoBot invoice for the given plan.

        Returns dict with invoice_id, bot_invoice_url, etc.
        """
        plan = checkout_product(plan_key)
        amount = str(plan["usd"])

        # Create payment record
        payment = await create_checkout_payment(
            telegram_id=telegram_id,
            plan_key=plan_key,
            method="cryptobot",
            amount=float(amount),
            currency="USDT",
        )

        result = await self._request(
            "POST",
            "createInvoice",
            params={
                "currency_type": "crypto",
                "asset": "USDT",
                "amount": amount,
                "description": f"VelTon VPN — {plan['name']}",
                "payload": f"{payment.id}:{telegram_id}:{plan_key}",
                "paid_btn_name": "callback",
                "paid_btn_url": f"https://t.me/{await get_bot_username()}",
                "expires_in": 3600,  # 1 hour
            },
        )

        # Update payment with external ID
        if "invoice_id" in result:
            await crud.update_payment_external_id(payment.id, str(result["invoice_id"]))
        else:
            raise RuntimeError("Missing CryptoBot invoice ID")

        logger.info("invoice_created")
        return {
            "payment_id": payment.id,
            "invoice_id": result.get("invoice_id"),
            "pay_url": result.get("bot_invoice_url") or result.get("pay_url"),
            "amount": amount,
            "currency": "USDT",
        }

    async def check_invoice(self, invoice_id: str) -> Dict[str, Any]:
        """Check the status of an invoice."""
        result = await self._request(
            "GET",
            "getInvoices",
            params={"invoice_ids": invoice_id},
        )
        if isinstance(result, dict) and "items" in result:
            items = result["items"]
            if items:
                return items[0]
        elif isinstance(result, list) and result:
            return result[0]
        return {}

    async def is_invoice_paid(self, invoice_id: str) -> bool:
        """Check if an invoice is paid."""
        invoice = await self.check_invoice(invoice_id)
        return invoice.get("status") == "paid"


def invoice_matches_payment(payment: Any, invoice: Dict[str, Any]) -> bool:
    """Verify a CryptoBot invoice really belongs to and covers ``payment``."""
    if not isinstance(invoice, dict) or invoice.get("status") != "paid":
        return False

    inv_id = invoice.get("invoice_id")
    if payment.external_id and inv_id is not None:
        if str(inv_id) != str(payment.external_id):
            return False

    expected_payload = f"{payment.id}:{payment.telegram_id}:{payment.plan_key}"
    payload = invoice.get("payload")
    if payload is not None and str(payload) != "" and str(payload) != expected_payload:
        return False

    asset = invoice.get("asset") or invoice.get("paid_asset")
    expected_currency = str(getattr(payment, "currency", "") or "USDT").upper()
    if payment.plan_key.startswith("traffic") and (
        not payment.external_id or inv_id is None or payload != expected_payload or not asset
    ):
        return False
    if asset and str(asset).upper() != expected_currency:
        return False

    raw_amount = invoice.get("amount")
    if raw_amount is None:
        raw_amount = invoice.get("paid_amount")
    if raw_amount is None:
        return False

    try:
        paid_value = float(raw_amount)
        expected_value = float(payment.amount)
    except (TypeError, ValueError):
        return False

    return paid_value + 1e-6 >= expected_value


# Global instance
cryptobot = CryptoBotService()
