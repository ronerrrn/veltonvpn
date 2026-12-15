"""One promo redemption flow for Telegram and the Mini App."""

from loguru import logger

from bot.config import PLANS
from bot.database import crud
from bot.services.activation import (
    ActivationResult, activate_subscription, create_grant, extend_subscription,
)


class PromoError(ValueError):
    """Validation failure that can be shown to the user."""


_ERRORS = {
    "not_found": "Промокод не найден. Проверьте правильность ввода.",
    "bound": "Этот промокод выдан другому пользователю.",
    "inactive": "Промокод отключён.",
    "expired": "Срок действия промокода истёк.",
    "already_used": "Вы уже использовали этот промокод.",
    "exhausted": "Лимит активаций промокода исчерпан.",
}


async def redeem_promo(code: str, telegram_id: int, username: str | None = None) -> ActivationResult:
    code = code.strip().upper()
    promo = await crud.get_promo_code(code)
    if not promo:
        raise PromoError(_ERRORS["not_found"])

    # This conditional write also checks the recipient, expiry, usage and quota.
    error = await crud.claim_promo_code(promo.id, telegram_id)
    if error:
        raise PromoError(_ERRORS[error])

    try:
        if promo.reward_type == "plan" and promo.reward_plan_key in PLANS:
            result = await activate_subscription(telegram_id, promo.reward_plan_key, username)
        elif promo.reward_type == "days" and (promo.reward_days or 0) > 0:
            days = promo.reward_days
            traffic = int(promo.reward_traffic_gb * (days / 30) * 1024**3)
            sub = await crud.get_active_subscription(telegram_id)
            created = sub is None
            if created:
                sub = await create_grant(
                    telegram_id, "promo", days, traffic, username, f"PROMO:{code} TG:{telegram_id}",
                )
                expires = sub.expires_at
            else:
                expires = await extend_subscription(sub, days, traffic)
            result = ActivationResult(
                created=created, plan_key="promo", plan_name="Промокод", days=days,
                traffic_bytes=traffic, expires_at=expires, subscription_url=sub.subscription_url,
                marzban_username=sub.marzban_username,
            )
        else:
            raise PromoError("Неверные условия промокода. Обратитесь в поддержку.")
    except Exception:
        await crud.release_promo_claim(promo.id, telegram_id)
        raise

    # A history or notification failure must never allow a second grant.
    try:
        await crud.create_payment(
            telegram_id=telegram_id, plan_key=result.plan_key, method="promo",
            amount=0, currency="PROMO", external_id=code, status="paid",
        )
    except Exception:
        logger.exception("Could not record redeemed promo {} for {}", promo.id, telegram_id)
    return result
