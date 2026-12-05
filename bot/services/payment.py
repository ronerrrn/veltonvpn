"""VelTon VPN Bot — Payment Services.

Handles Telegram Stars and CryptoBot payments.
"""

from typing import Any, Dict, Optional

import aiohttp
from loguru import logger

from bot.config import PLANS, settings
from bot.database import crud
from bot.utils.bot_info import get_bot_username


# ═══════════════════════════════════════════════════════════════
#  CRYPTOBOT PAYMENT SERVICE
# ═══════════════════════════════════════════════════════════════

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

        async with aiohttp.ClientSession() as session:
            async with session.request(
                method, url, headers=headers, json=params
            ) as resp:
                data = await resp.json()
                if not data.get("ok"):
                    logger.error(f"CryptoBot error: {data}")
                    raise Exception(f"CryptoBot API error: {data.get('error')}")
                return data.get("result", {})

    async def create_invoice(
        self,
        telegram_id: int,
        plan_key: str,
    ) -> Dict[str, Any]:
        """Create a CryptoBot invoice for the given plan.

        Returns dict with invoice_id, bot_invoice_url, etc.
        """
        plan = PLANS[plan_key]
        amount = str(plan["usd"])

        # Create payment record
        payment = await crud.create_payment(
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
            await crud.update_payment_status(
                payment.id,
                status="pending",
            )
            # Store the invoice_id as external_id
            from bot.database import async_session
            from bot.database.models import Payment
            from sqlalchemy import update

            async with async_session() as session:
                await session.execute(
                    update(Payment)
                    .where(Payment.id == payment.id)
                    .values(external_id=str(result["invoice_id"]))
                )
                await session.commit()

        logger.info(
            f"Created CryptoBot invoice {result.get('invoice_id')} "
            f"for user {telegram_id}, plan {plan_key}"
        )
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


# Global instance
cryptobot = CryptoBotService()
