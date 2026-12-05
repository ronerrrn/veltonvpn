"""VelTon VPN — Referral rewards.

* The referrer gets ``FIRST_PAYMENT_BONUS_DAYS`` (10) days once an invited
  user makes their first real payment.
* Every following payment of the invited user gives
  ``RENEWAL_BONUS_DAYS_PER_MONTH`` (5) days for each paid month.
* If the referrer has no active subscription at that moment, days are
  accumulated and applied automatically on the next activation.
"""

from datetime import datetime, timedelta
from typing import Optional

from loguru import logger

from bot.config import PLANS, settings
from bot.database import crud
from bot.services.marzban import marzban
from bot.utils.notify import send_message

FIRST_PAYMENT_BONUS_DAYS = 10
RENEWAL_BONUS_DAYS_PER_MONTH = 5
ADVERTISER_COMMISSION_PERCENT = 50


def format_money(amount: float, currency: str) -> str:
    cur = (currency or "").upper()
    if cur in ("XTR", "STARS"):
        return f"{amount:.2f} ⭐"
    if cur == "RUB":
        return f"{amount:.2f} ₽"
    if cur in ("USD", "USDT"):
        return f"${amount:.2f}"
    return f"{amount:.2f} {cur}".strip()


def _bonus_traffic_bytes(days: int) -> int:
    """Traffic granted together with referral bonus days."""
    return int(settings.default_traffic_limit_gb * (days / 30) * 1024**3)


def _plan_months(plan_key: str) -> int:
    """Whole months covered by a plan, minimum 1."""
    plan = PLANS.get(plan_key)
    if not plan:
        return 1
    return max(1, int(plan["days"]) // 30)


async def apply_pending_referral_bonus(telegram_id: int) -> int:
    """Apply accumulated referral days to the user's active subscription.

    Returns the number of days applied (0 when there is no active subscription
    or nothing pending). Never raises — a bonus must not break a payment flow.
    """
    try:
        sub = await crud.get_active_subscription(telegram_id)
        if not sub:
            return 0

        days = await crud.claim_pending_bonus_days(telegram_id)
        if days <= 0:
            return 0

        try:
            await marzban.extend_user(
                username=sub.marzban_username,
                extra_days=days,
                extra_traffic_bytes=_bonus_traffic_bytes(days),
            )
        except Exception:
            await crud.add_pending_bonus_days(telegram_id, days)
            raise

        now = datetime.utcnow()
        base_date = max(sub.expires_at or now, now)
        await crud.set_subscription_expiry(sub.id, base_date + timedelta(days=days))
        logger.info(f"Applied {days} referral bonus day(s) to user {telegram_id}")
        return days
    except Exception as exc:
        logger.error(f"Referral bonus application failed for {telegram_id}: {exc}")
        return 0


async def _credit_advertiser_commission(
    invited_telegram_id: int,
    advertiser_id: int,
    payment_id: Optional[int],
) -> Optional[int]:
    """Credit 50% of a payment to an advertiser. Never raises."""
    if not payment_id:
        return None

    payment = await crud.get_payment_by_id(payment_id)
    if not payment or payment.amount <= 0:
        return None

    commission = round(payment.amount * ADVERTISER_COMMISSION_PERCENT / 100, 2)
    credited = await crud.add_advertiser_earning(
        payment_id=payment_id,
        advertiser_telegram_id=advertiser_id,
        invited_telegram_id=invited_telegram_id,
        amount=commission,
        currency=payment.currency,
        percent=ADVERTISER_COMMISSION_PERCENT,
    )
    if not credited:
        return None

    totals = await crud.get_advertiser_totals(advertiser_id)
    totals_text = "\n".join(
        f"• {format_money(total, currency)}"
        for currency, total in sorted(totals.items())
    )
    await send_message(
        advertiser_id,
        "💼 <b>Партнёрская комиссия 50%</b>\n\n"
        f"Приглашённый пользователь оплатил подписку.\n"
        f"Начислено: <b>{format_money(commission, payment.currency)}</b>\n\n"
        f"Всего заработано:\n{totals_text}",
    )
    logger.info(
        f"Advertiser commission credited: advertiser={advertiser_id} "
        f"invited={invited_telegram_id} payment={payment_id} "
        f"amount={commission} {payment.currency}"
    )
    return advertiser_id


async def reward_referral_for_payment(
    invited_telegram_id: int,
    payment_id: Optional[int],
    plan_key: str,
) -> Optional[int]:
    """Credit the referrer after an invited user's paid activation.

    Advertisers receive 50% of the payment in money; regular referrers get
    the first-payment bonus and then 5 days per paid month. Returns the
    referrer's Telegram ID when a bonus was credited, otherwise ``None``.
    Never raises.
    """
    try:
        invited = await crud.get_user(invited_telegram_id)
        if not invited or not invited.referred_by:
            return None

        referrer = await crud.get_user(int(invited.referred_by))
        if referrer and referrer.is_advertiser:
            return await _credit_advertiser_commission(
                invited_telegram_id, int(invited.referred_by), payment_id
            )

        if not invited.referral_bonus_awarded:
            bonus_days = FIRST_PAYMENT_BONUS_DAYS
            referrer_id = await crud.claim_referral_bonus(
                invited_telegram_id, bonus_days, payment_id=payment_id
            )
            if not referrer_id:
                return None
            is_first = True
        else:
            # Repeat payments require an id to be credited exactly once.
            if not payment_id:
                return None
            months = _plan_months(plan_key)
            bonus_days = RENEWAL_BONUS_DAYS_PER_MONTH * months
            credited = await crud.claim_payment_referral_bonus(
                payment_id=payment_id,
                invited_telegram_id=invited_telegram_id,
                referrer_id=int(invited.referred_by),
                days=bonus_days,
            )
            if not credited:
                return None
            referrer_id = int(invited.referred_by)
            is_first = False

        applied = await apply_pending_referral_bonus(referrer_id)
        pending = await crud.get_pending_bonus_days(referrer_id)

        if is_first:
            headline = (
                f"Твой друг оформил подписку — тебе начислено "
                f"<b>+{bonus_days} дней</b>."
            )
        else:
            headline = (
                f"Твой друг оплатил подписку — тебе начислено "
                f"<b>+{bonus_days} дней</b> "
                f"({RENEWAL_BONUS_DAYS_PER_MONTH} за каждый оплаченный месяц)."
            )

        if applied > 0:
            tail = f"К подписке добавлено дней: <b>{applied}</b>."
        else:
            tail = (
                f"Дни добавятся при следующей активации подписки "
                f"(накоплено: <b>{pending} дн.</b>)."
            )

        await send_message(referrer_id, f"🎁 <b>Реферальный бонус!</b>\n\n{headline}\n{tail}")
        logger.info(
            f"Referral bonus credited: invited={invited_telegram_id} "
            f"payment={payment_id} referrer={referrer_id} "
            f"days={bonus_days} applied={applied}"
        )
        return referrer_id
    except Exception as exc:
        logger.error(
            f"Referral bonus award failed for invited user "
            f"{invited_telegram_id}: {exc}"
        )
        return None
