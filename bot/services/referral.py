"""VelTon VPN — Referral rewards.

* Regular referrers earn bonus currency (1 bonus = 1 RUB):
  - First month of an invited user: ``FIRST_MONTH_BONUS`` (75) bonuses.
  - Each additional paid month (including months 2+ of a multi-month first
    purchase and all renewals): ``RENEWAL_MONTH_BONUS`` (35) bonuses.
* Bonuses can be spent to pay up to 100% of a subscription or withdrawn
  starting from ``MIN_BONUS_WITHDRAWAL`` (3000) bonuses.
* Advertisers continue to earn 50% cash commission.
"""

from typing import Optional

from loguru import logger

from bot.config import PLANS
from bot.database import crud
from bot.utils.notify import send_message

FIRST_MONTH_BONUS = 75
RENEWAL_MONTH_BONUS = 35
MIN_BONUS_WITHDRAWAL = 3000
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


def _plan_months(plan_key: str) -> int:
    """Whole months covered by a plan, minimum 1."""
    plan = PLANS.get(plan_key)
    if not plan:
        return 1
    return max(1, int(plan["days"]) // 30)


def calculate_referral_bonus(is_first: bool, months: int) -> int:
    """Compute bonus currency earned for an invited user's payment."""
    whole_months = max(1, months)
    if is_first:
        return FIRST_MONTH_BONUS + RENEWAL_MONTH_BONUS * (whole_months - 1)
    return RENEWAL_MONTH_BONUS * whole_months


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
        f"Приглашённый пользователь совершил покупку.\n"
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
    *, traffic_bonus: Optional[int] = None,
) -> Optional[int]:
    """Credit the referrer after an invited user's paid activation.

    Payments covered 100% by bonuses do not generate referral rewards.
    Advertisers receive 50% of the payment in money; regular referrers get
    75 bonuses for the first month and 35 bonuses for each additional month.
    Traffic rewards retry via fulfillment on storage errors.
    """
    try:
        if payment_id:
            payment = await crud.get_payment_by_id(payment_id)
            if payment and (payment.method == "bonus" or payment.amount <= 0):
                return None

        if traffic_bonus is not None:
            # Recovery may run after a referrer switched to or from RevShare.
            # A settled order must never be rewarded via both ledgers.
            from bot.database.models import AdvertiserEarning, ReferralBonus
            from sqlalchemy import select
            async with crud.async_session() as db:
                if await db.scalar(
                    select(ReferralBonus.id).where(ReferralBonus.payment_id == payment_id).union_all(
                        select(AdvertiserEarning.id).where(AdvertiserEarning.payment_id == payment_id)
                    )
                ):
                    return None

        invited = await crud.get_user(invited_telegram_id)
        if not invited or not invited.referred_by:
            return None

        referrer = await crud.get_user(int(invited.referred_by))
        if referrer and referrer.is_advertiser:
            return await _credit_advertiser_commission(
                invited_telegram_id, int(invited.referred_by), payment_id
            )

        months = _plan_months(plan_key)
        if traffic_bonus is None and not invited.referral_bonus_awarded:
            bonus_amount = calculate_referral_bonus(is_first=True, months=months)
            referrer_id = await crud.claim_referral_bonus_amount(
                invited_telegram_id, bonus_amount, payment_id=payment_id
            )
            if not referrer_id:
                return None
            is_first = True
        else:
            # Repeat payments require an id to be credited exactly once.
            if not payment_id:
                return None
            bonus_amount = (traffic_bonus if traffic_bonus is not None
                            else calculate_referral_bonus(is_first=False, months=months))
            credited = await crud.claim_payment_referral_bonus_amount(
                payment_id=payment_id,
                invited_telegram_id=invited_telegram_id,
                referrer_id=int(invited.referred_by),
                bonus_amount=bonus_amount,
            )
            if not credited:
                return None
            referrer_id = int(invited.referred_by)
            is_first = False

        balance = await crud.get_bonus_balance(referrer_id)

        if traffic_bonus is not None:
            headline = f"Твой друг докупил трафик — тебе начислено <b>+{bonus_amount} бонусов</b>."
        elif is_first:
            headline = (
                f"Твой друг оформил подписку — тебе начислено "
                f"<b>+{bonus_amount} бонусов</b>."
            )
        else:
            headline = (
                f"Твой друг продлил подписку — тебе начислено "
                f"<b>+{bonus_amount} бонусов</b> "
                f"({RENEWAL_MONTH_BONUS} за каждый оплаченный месяц)."
            )

        action = "💸 Вывести бонусы" if balance >= MIN_BONUS_WITHDRAWAL else "💡 Как вывести бонусы?"
        tail = (
            f"Текущий баланс: <b>{balance} бонусов</b> (1 бонус = 1 ₽).\n"
            f"Бонусами можно оплатить подписку или трафик. Для вывода от {MIN_BONUS_WITHDRAWAL} б. "
            f"открой /start → «🎁 Бонусы за друзей» → «{action}»."
        )

        await send_message(referrer_id, f"🎁 <b>Реферальный бонус!</b>\n\n{headline}\n{tail}")
        logger.info(
            f"Referral bonus credited: invited={invited_telegram_id} "
            f"payment={payment_id} referrer={referrer_id} "
            f"bonus={bonus_amount} balance={balance}"
        )
        return referrer_id
    except Exception as exc:
        if traffic_bonus is not None:
            raise
        logger.error(
            f"Referral bonus award failed for invited user "
            f"{invited_telegram_id}: {exc}"
        )
        return None
