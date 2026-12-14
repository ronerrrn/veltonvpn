"""VelTon VPN Bot — CRUD operations."""

from datetime import datetime, timedelta
from typing import Optional, List
import secrets

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from bot.database import async_session
from bot.utils.helpers import parse_subscription_query
from bot.database.models import (
    AdvertiserEarning,
    AdvertiserPayout,
    BonusWithdrawal,
    Payment,
    PromoCode,
    PromoUsage,
    ReferralBonus,
    ServerRequest,
    Subscription,
    User,
)


# ═══════════════════════════════════════════════════════════════
#  USERS
# ═══════════════════════════════════════════════════════════════

async def get_or_create_user(
    telegram_id: int,
    username: Optional[str] = None,
    first_name: Optional[str] = None,
    last_name: Optional[str] = None,
    language_code: str = "ru",
    referred_by: Optional[int] = None,
) -> User:
    async with async_session() as session:
        result = await session.execute(
            select(User).where(User.telegram_id == telegram_id)
        )
        user = result.scalar_one_or_none()

        if user is None:
            user = User(
                telegram_id=telegram_id,
                username=username,
                first_name=first_name,
                last_name=last_name,
                language_code=language_code,
                referral_code=secrets.token_urlsafe(8),
                referred_by=referred_by,
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)
        else:
            changed = False
            if user.username != username:
                user.username = username
                changed = True
            if user.first_name != first_name:
                user.first_name = first_name
                changed = True
            if user.last_name != last_name:
                user.last_name = last_name
                changed = True
            # Users created before the referral feature may not have a code yet
            if not user.referral_code:
                user.referral_code = secrets.token_urlsafe(8)
                changed = True
            if changed:
                await session.commit()

        return user


async def get_user(telegram_id: int) -> Optional[User]:
    async with async_session() as session:
        result = await session.execute(
            select(User).where(User.telegram_id == telegram_id)
        )
        return result.scalar_one_or_none()


async def get_user_by_username(username: str) -> Optional[User]:
    clean = username.strip().lstrip("@").lower()
    if not clean:
        return None
    async with async_session() as session:
        result = await session.execute(
            select(User).where(func.lower(User.username) == clean)
        )
        return result.scalar_one_or_none()


async def resolve_user(identifier: str) -> Optional[User]:
    """Find user by Telegram ID or @username."""
    raw = (identifier or "").strip()
    if not raw:
        return None
    if raw.isdigit():
        return await get_user(int(raw))
    return await get_user_by_username(raw)


async def get_user_by_referral(code: str) -> Optional[User]:
    async with async_session() as session:
        result = await session.execute(
            select(User).where(User.referral_code == code)
        )
        return result.scalar_one_or_none()


async def count_referrals(telegram_id: int) -> int:
    async with async_session() as session:
        result = await session.execute(
            select(func.count())
            .select_from(User)
            .where(User.referred_by == telegram_id)
        )
        return int(result.scalar_one() or 0)


async def count_rewarded_referrals(telegram_id: int) -> int:
    """Number of invited users whose first payment already paid a bonus."""
    async with async_session() as session:
        result = await session.execute(
            select(func.count())
            .select_from(User)
            .where(
                User.referred_by == telegram_id,
                User.referral_bonus_awarded.is_(True),
            )
        )
        return int(result.scalar_one() or 0)


async def attach_referrer(telegram_id: int, referrer_id: int) -> bool:
    """Attach a referrer to an existing user if they don't have one yet."""
    if telegram_id == referrer_id:
        return False
    async with async_session() as session:
        result = await session.execute(
            update(User)
            .where(
                User.telegram_id == telegram_id,
                User.referred_by.is_(None),
            )
            .values(referred_by=referrer_id)
        )
        await session.commit()
        return result.rowcount == 1


async def get_pending_bonus_days(telegram_id: int) -> int:
    async with async_session() as session:
        result = await session.execute(
            select(func.coalesce(User.pending_bonus_days, 0)).where(
                User.telegram_id == telegram_id
            )
        )
        return int(result.scalar_one_or_none() or 0)


async def claim_referral_bonus(
    invited_telegram_id: int,
    days: int,
    payment_id: Optional[int] = None,
) -> Optional[int]:
    """Award the one-time referral bonus for an invited user's first payment.

    The ``referral_bonus_awarded`` flag is flipped atomically so that two
    payment callbacks can never credit the same friend twice. The bonus is
    added to the referrer's pending days in the same transaction.
    """
    async with async_session() as session:
        claimed = await session.execute(
            update(User)
            .where(
                User.telegram_id == invited_telegram_id,
                User.referred_by.isnot(None),
                or_(
                    User.referral_bonus_awarded.is_(None),
                    User.referral_bonus_awarded.is_(False),
                ),
            )
            .values(referral_bonus_awarded=True)
        )
        if claimed.rowcount != 1:
            await session.rollback()
            return None

        result = await session.execute(
            select(User.referred_by).where(
                User.telegram_id == invited_telegram_id
            )
        )
        referrer_id = result.scalar_one_or_none()
        if not referrer_id:
            await session.rollback()
            return None

        await session.execute(
            update(User)
            .where(User.telegram_id == referrer_id)
            .values(
                pending_bonus_days=func.coalesce(User.pending_bonus_days, 0) + days
            )
        )
        if payment_id:
            session.add(
                ReferralBonus(
                    payment_id=payment_id,
                    invited_telegram_id=invited_telegram_id,
                    referrer_telegram_id=int(referrer_id),
                    days=days,
                )
            )
        await session.commit()
        return int(referrer_id)


async def claim_payment_referral_bonus(
    payment_id: int,
    invited_telegram_id: int,
    referrer_id: int,
    days: int,
) -> bool:
    """Credit a repeat-payment referral bonus exactly once per payment.

    Returns ``True`` when the bonus was credited. The unique ``payment_id``
    constraint plus a single transaction prevents double crediting when the
    bot and web callbacks race each other.
    """
    async with async_session() as session:
        existing = await session.execute(
            select(ReferralBonus.id).where(ReferralBonus.payment_id == payment_id)
        )
        if existing.scalar_one_or_none() is not None:
            return False

        session.add(
            ReferralBonus(
                payment_id=payment_id,
                invited_telegram_id=invited_telegram_id,
                referrer_telegram_id=referrer_id,
                days=days,
            )
        )
        await session.execute(
            update(User)
            .where(User.telegram_id == referrer_id)
            .values(
                pending_bonus_days=func.coalesce(User.pending_bonus_days, 0) + days
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            return False
        return True


async def claim_pending_bonus_days(telegram_id: int) -> int:
    """Atomically take the accumulated bonus days off the user's balance."""
    async with async_session() as session:
        result = await session.execute(
            select(func.coalesce(User.pending_bonus_days, 0)).where(
                User.telegram_id == telegram_id
            )
        )
        days = int(result.scalar_one_or_none() or 0)
        if days <= 0:
            return 0

        taken = await session.execute(
            update(User)
            .where(
                User.telegram_id == telegram_id,
                func.coalesce(User.pending_bonus_days, 0) == days,
            )
            .values(pending_bonus_days=0)
        )
        await session.commit()
        return days if taken.rowcount == 1 else 0


async def add_pending_bonus_days(telegram_id: int, days: int) -> None:
    async with async_session() as session:
        await session.execute(
            update(User)
            .where(User.telegram_id == telegram_id)
            .values(
                pending_bonus_days=func.coalesce(User.pending_bonus_days, 0) + days
            )
        )
        await session.commit()


async def get_bonus_balance(telegram_id: int) -> int:
    async with async_session() as session:
        result = await session.execute(
            select(func.coalesce(User.bonus_balance, 0)).where(
                User.telegram_id == telegram_id
            )
        )
        return int(result.scalar_one_or_none() or 0)


async def add_bonus_balance(telegram_id: int, amount: int) -> None:
    """Credit bonus currency to a user's balance."""
    if amount <= 0:
        return
    async with async_session() as session:
        await session.execute(
            update(User)
            .where(User.telegram_id == telegram_id)
            .values(
                bonus_balance=func.coalesce(User.bonus_balance, 0) + amount
            )
        )
        await session.commit()


async def spend_bonus_balance(telegram_id: int, amount: int) -> bool:
    """Atomically deduct bonus currency from a user's balance."""
    if amount <= 0:
        return False
    async with async_session() as session:
        result = await session.execute(
            update(User)
            .where(
                User.telegram_id == telegram_id,
                func.coalesce(User.bonus_balance, 0) >= amount,
            )
            .values(
                bonus_balance=func.coalesce(User.bonus_balance, 0) - amount
            )
        )
        await session.commit()
        return result.rowcount == 1


async def claim_referral_bonus_amount(
    invited_telegram_id: int,
    bonus_amount: int,
    payment_id: Optional[int] = None,
) -> Optional[int]:
    """Award the one-time first-payment referral bonus in bonus currency."""
    async with async_session() as session:
        claimed = await session.execute(
            update(User)
            .where(
                User.telegram_id == invited_telegram_id,
                User.referred_by.isnot(None),
                or_(
                    User.referral_bonus_awarded.is_(None),
                    User.referral_bonus_awarded.is_(False),
                ),
            )
            .values(referral_bonus_awarded=True)
        )
        if claimed.rowcount != 1:
            await session.rollback()
            return None

        result = await session.execute(
            select(User.referred_by).where(
                User.telegram_id == invited_telegram_id
            )
        )
        referrer_id = result.scalar_one_or_none()
        if not referrer_id:
            await session.rollback()
            return None

        await session.execute(
            update(User)
            .where(User.telegram_id == referrer_id)
            .values(
                bonus_balance=func.coalesce(User.bonus_balance, 0) + bonus_amount
            )
        )
        if payment_id:
            session.add(
                ReferralBonus(
                    payment_id=payment_id,
                    invited_telegram_id=invited_telegram_id,
                    referrer_telegram_id=int(referrer_id),
                    days=0,
                    bonus_amount=bonus_amount,
                )
            )
        await session.commit()
        return int(referrer_id)


async def claim_payment_referral_bonus_amount(
    payment_id: int,
    invited_telegram_id: int,
    referrer_id: int,
    bonus_amount: int,
) -> bool:
    """Credit a repeat-payment referral bonus in bonus currency once per payment."""
    async with async_session() as session:
        existing = await session.execute(
            select(ReferralBonus.id).where(ReferralBonus.payment_id == payment_id)
        )
        if existing.scalar_one_or_none() is not None:
            return False

        session.add(
            ReferralBonus(
                payment_id=payment_id,
                invited_telegram_id=invited_telegram_id,
                referrer_telegram_id=referrer_id,
                days=0,
                bonus_amount=bonus_amount,
            )
        )
        await session.execute(
            update(User)
            .where(User.telegram_id == referrer_id)
            .values(
                bonus_balance=func.coalesce(User.bonus_balance, 0) + bonus_amount
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            return False
        return True


async def create_bonus_withdrawal(
    telegram_id: int,
    amount: int,
    requisites: str,
) -> Optional[BonusWithdrawal]:
    """Atomically reserve bonus_balance and create a pending withdrawal request."""
    if amount <= 0:
        return None
    async with async_session() as session:
        deducted = await session.execute(
            update(User)
            .where(
                User.telegram_id == telegram_id,
                func.coalesce(User.bonus_balance, 0) >= amount,
            )
            .values(
                bonus_balance=func.coalesce(User.bonus_balance, 0) - amount
            )
        )
        if deducted.rowcount != 1:
            await session.rollback()
            return None

        withdrawal = BonusWithdrawal(
            telegram_id=telegram_id,
            amount=amount,
            requisites=requisites.strip(),
            status="pending",
        )
        session.add(withdrawal)
        await session.commit()
        await session.refresh(withdrawal)
        return withdrawal


async def get_bonus_withdrawal(withdrawal_id: int) -> Optional[BonusWithdrawal]:
    async with async_session() as session:
        result = await session.execute(
            select(BonusWithdrawal).where(BonusWithdrawal.id == withdrawal_id)
        )
        return result.scalar_one_or_none()


async def get_pending_bonus_withdrawals(limit: int = 100) -> List[BonusWithdrawal]:
    async with async_session() as session:
        result = await session.execute(
            select(BonusWithdrawal)
            .where(BonusWithdrawal.status == "pending")
            .order_by(BonusWithdrawal.created_at.asc(), BonusWithdrawal.id.asc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def get_user_bonus_withdrawals(
    telegram_id: int, limit: int = 20
) -> List[BonusWithdrawal]:
    async with async_session() as session:
        result = await session.execute(
            select(BonusWithdrawal)
            .where(BonusWithdrawal.telegram_id == telegram_id)
            .order_by(BonusWithdrawal.created_at.desc(), BonusWithdrawal.id.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def get_all_bonus_withdrawals(limit: int = 50) -> List[BonusWithdrawal]:
    async with async_session() as session:
        result = await session.execute(
            select(BonusWithdrawal)
            .order_by(BonusWithdrawal.created_at.desc(), BonusWithdrawal.id.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def set_bonus_withdrawal_status(
    withdrawal_id: int,
    status: str,
    admin_id: Optional[int] = None,
) -> Optional[BonusWithdrawal]:
    """Update pending bonus withdrawal status; refund balance if rejected."""
    async with async_session() as session:
        now = datetime.utcnow()
        values: dict = {"status": status}
        if admin_id is not None:
            values["created_by"] = admin_id
        if status == "paid":
            values["paid_at"] = now

        result = await session.execute(
            update(BonusWithdrawal)
            .where(
                BonusWithdrawal.id == withdrawal_id,
                BonusWithdrawal.status == "pending",
            )
            .values(**values)
        )
        if result.rowcount != 1:
            await session.rollback()
            return None

        withdrawal_res = await session.execute(
            select(BonusWithdrawal).where(BonusWithdrawal.id == withdrawal_id)
        )
        withdrawal = withdrawal_res.scalar_one_or_none()

        if status == "rejected" and withdrawal:
            await session.execute(
                update(User)
                .where(User.telegram_id == withdrawal.telegram_id)
                .values(
                    bonus_balance=func.coalesce(User.bonus_balance, 0) + withdrawal.amount
                )
            )

        await session.commit()
        return withdrawal


# ═══════════════════════════════════════════════════════════════
#  ADVERTISER (50% REVENUE SHARE) PROGRAM
# ═══════════════════════════════════════════════════════════════

async def set_advertiser(telegram_id: int, enabled: bool = True) -> bool:
    """Enable or disable the 50% advertiser program for a user."""
    async with async_session() as session:
        result = await session.execute(
            update(User)
            .where(User.telegram_id == telegram_id)
            .values(is_advertiser=enabled)
        )
        await session.commit()
        return result.rowcount == 1


async def get_advertisers() -> List[User]:
    async with async_session() as session:
        result = await session.execute(
            select(User)
            .where(User.is_advertiser.is_(True))
            .order_by(User.created_at.desc())
        )
        return list(result.scalars().all())


async def add_advertiser_earning(
    payment_id: int,
    advertiser_telegram_id: int,
    invited_telegram_id: int,
    amount: float,
    currency: str,
    percent: int = 50,
) -> bool:
    """Record an advertiser commission exactly once per payment."""
    async with async_session() as session:
        existing = await session.execute(
            select(AdvertiserEarning.id).where(
                AdvertiserEarning.payment_id == payment_id
            )
        )
        if existing.scalar_one_or_none() is not None:
            return False

        session.add(
            AdvertiserEarning(
                payment_id=payment_id,
                advertiser_telegram_id=advertiser_telegram_id,
                invited_telegram_id=invited_telegram_id,
                amount=amount,
                currency=currency.upper(),
                percent=percent,
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            return False
        return True


async def get_advertiser_earnings(advertiser_id: int) -> List[AdvertiserEarning]:
    async with async_session() as session:
        result = await session.execute(
            select(AdvertiserEarning)
            .where(AdvertiserEarning.advertiser_telegram_id == advertiser_id)
            .order_by(AdvertiserEarning.created_at.desc())
        )
        return list(result.scalars().all())


async def get_advertiser_totals(advertiser_id: int) -> dict:
    """Total commission per currency, e.g. {"XTR": 120.0, "RUB": 540.0}."""
    earnings = await get_advertiser_earnings(advertiser_id)
    totals: dict = {}
    for earning in earnings:
        totals[earning.currency] = totals.get(earning.currency, 0.0) + earning.amount
    return totals


async def count_advertiser_payers(advertiser_id: int) -> int:
    """Number of distinct invited users that generated a commission."""
    async with async_session() as session:
        result = await session.execute(
            select(func.count(func.distinct(AdvertiserEarning.invited_telegram_id)))
            .select_from(AdvertiserEarning)
            .where(AdvertiserEarning.advertiser_telegram_id == advertiser_id)
        )
        return int(result.scalar_one() or 0)


async def get_advertiser_payout_totals(
    advertiser_id: int,
    statuses: Optional[List[str]] = None,
) -> dict:
    """Total payout amount per currency for the given statuses."""
    async with async_session() as session:
        query = select(AdvertiserPayout).where(
            AdvertiserPayout.advertiser_telegram_id == advertiser_id
        )
        if statuses:
            query = query.where(AdvertiserPayout.status.in_(statuses))
        result = await session.execute(query)
        totals: dict = {}
        for payout in result.scalars().all():
            totals[payout.currency] = (
                totals.get(payout.currency, 0.0) + payout.amount
            )
        return totals


async def get_advertiser_available_totals(advertiser_id: int) -> dict:
    """Earned minus pending and paid payouts, per currency."""
    earned = await get_advertiser_totals(advertiser_id)
    reserved = await get_advertiser_payout_totals(
        advertiser_id, statuses=["pending", "paid"]
    )
    available: dict = {}
    for currency, amount in earned.items():
        left = round(amount - reserved.get(currency, 0.0), 2)
        if left > 0:
            available[currency] = left
    return available


async def create_advertiser_payout(
    advertiser_id: int,
    amount: float,
    currency: str,
    requisites: str,
) -> AdvertiserPayout:
    async with async_session() as session:
        payout = AdvertiserPayout(
            advertiser_telegram_id=advertiser_id,
            amount=amount,
            currency=currency.upper(),
            status="pending",
            requisites=requisites,
        )
        session.add(payout)
        await session.commit()
        await session.refresh(payout)
        return payout


async def get_advertiser_payout(payout_id: int) -> Optional[AdvertiserPayout]:
    async with async_session() as session:
        result = await session.execute(
            select(AdvertiserPayout).where(AdvertiserPayout.id == payout_id)
        )
        return result.scalar_one_or_none()


async def get_pending_advertiser_payouts(limit: int = 100) -> List[AdvertiserPayout]:
    async with async_session() as session:
        result = await session.execute(
            select(AdvertiserPayout)
            .where(AdvertiserPayout.status == "pending")
            .order_by(AdvertiserPayout.created_at.asc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def get_advertiser_payouts(
    advertiser_id: int, limit: int = 50
) -> List[AdvertiserPayout]:
    async with async_session() as session:
        result = await session.execute(
            select(AdvertiserPayout)
            .where(AdvertiserPayout.advertiser_telegram_id == advertiser_id)
            .order_by(AdvertiserPayout.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def get_all_advertiser_payouts(limit: int = 50) -> List[AdvertiserPayout]:
    async with async_session() as session:
        result = await session.execute(
            select(AdvertiserPayout)
            .order_by(AdvertiserPayout.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def set_advertiser_payout_status(
    payout_id: int,
    status: str,
    admin_id: Optional[int] = None,
    comment: Optional[str] = None,
) -> bool:
    """Change a payout status. Only pending payouts can be processed."""
    values: dict = {"status": status}
    if status == "paid":
        values["paid_at"] = datetime.utcnow()
    if admin_id:
        values["created_by"] = admin_id
    if comment:
        values["comment"] = comment

    async with async_session() as session:
        result = await session.execute(
            update(AdvertiserPayout)
            .where(
                AdvertiserPayout.id == payout_id,
                AdvertiserPayout.status == "pending",
            )
            .values(**values)
        )
        await session.commit()
        return result.rowcount == 1


async def get_all_users(limit: Optional[int] = None) -> List[User]:
    async with async_session() as session:
        query = select(User).order_by(User.id.desc())
        if limit is not None:
            query = query.limit(limit)
        result = await session.execute(query)
        return list(result.scalars().all())


async def count_users() -> int:
    async with async_session() as session:
        result = await session.execute(select(func.count()).select_from(User))
        return int(result.scalar_one() or 0)


# ═══════════════════════════════════════════════════════════════
#  SUBSCRIPTIONS
# ═══════════════════════════════════════════════════════════════

async def create_subscription(
    telegram_id: int,
    marzban_username: str,
    plan_key: str,
    subscription_url: str,
    traffic_limit_bytes: int,
    expires_at: datetime,
) -> Subscription:
    async with async_session() as session:
        sub = Subscription(
            telegram_id=telegram_id,
            marzban_username=marzban_username,
            plan_key=plan_key,
            subscription_url=subscription_url,
            traffic_limit_bytes=traffic_limit_bytes,
            expires_at=expires_at,
            status="active",
        )
        session.add(sub)
        await session.commit()
        await session.refresh(sub)
        return sub


async def get_active_subscription(telegram_id: int) -> Optional[Subscription]:
    async with async_session() as session:
        result = await session.execute(
            select(Subscription).where(
                Subscription.telegram_id == telegram_id,
                Subscription.status == "active",
            )
        )
        return result.scalar_one_or_none()


async def get_subscriptions(telegram_id: int) -> List[Subscription]:
    async with async_session() as session:
        result = await session.execute(
            select(Subscription)
            .where(Subscription.telegram_id == telegram_id)
            .order_by(Subscription.created_at.desc())
        )
        return list(result.scalars().all())


async def update_subscription_status(sub_id: int, status: str) -> None:
    async with async_session() as session:
        await session.execute(
            update(Subscription)
            .where(Subscription.id == sub_id)
            .values(status=status, updated_at=datetime.utcnow())
        )
        await session.commit()


async def get_all_active_subscriptions() -> List[Subscription]:
    async with async_session() as session:
        result = await session.execute(
            select(Subscription).where(Subscription.status == "active")
        )
        return list(result.scalars().all())


async def count_active_subscriptions() -> int:
    async with async_session() as session:
        result = await session.execute(
            select(func.count())
            .select_from(Subscription)
            .where(Subscription.status == "active")
        )
        return int(result.scalar_one() or 0)


# ═══════════════════════════════════════════════════════════════
#  PAYMENTS
# ═══════════════════════════════════════════════════════════════

class InsufficientBonus(ValueError):
    pass


async def create_payment(
    telegram_id: int,
    plan_key: str,
    method: str,
    amount: float,
    currency: str,
    external_id: Optional[str] = None,
    bonus_spent: int = 0,
    status: str = "pending",
) -> Payment:
    async with async_session() as session:
        if bonus_spent < 0:
            raise ValueError("Negative bonus reservation")
        if bonus_spent:
            debit = await session.execute(
                update(User).where(
                    User.telegram_id == telegram_id, User.bonus_balance >= bonus_spent
                ).values(bonus_balance=User.bonus_balance - bonus_spent)
            )
            if debit.rowcount != 1:
                raise InsufficientBonus()
        payment = Payment(
            telegram_id=telegram_id,
            plan_key=plan_key,
            method=method,
            amount=amount,
            currency=currency,
            external_id=external_id,
            bonus_spent=bonus_spent,
            status=status,
        )
        session.add(payment)
        await session.commit()
        await session.refresh(payment)
        return payment


async def update_payment_status(
    payment_id: int,
    status: str,
    telegram_charge_id: Optional[str] = None,
) -> None:
    async with async_session() as session:
        values: dict = {"status": status, "updated_at": datetime.utcnow()}
        if telegram_charge_id:
            values["telegram_charge_id"] = telegram_charge_id
        await session.execute(
            update(Payment).where(Payment.id == payment_id).values(**values)
        )
        await session.commit()


async def update_payment_external_id(payment_id: int, external_id: str) -> None:
    """Store the provider transaction id for a payment."""
    async with async_session() as session:
        await session.execute(
            update(Payment)
            .where(Payment.id == payment_id)
            .values(external_id=external_id, updated_at=datetime.utcnow())
        )
        await session.commit()


async def claim_payment_for_activation(
    payment_id: int,
    stale_after_seconds: int = 600,
) -> bool:
    """Atomically mark a payment as being activated.

    The web callback and the bot's manual status check run in separate
    processes, so a per-process asyncio lock is not enough. The conditional
    UPDATE guarantees that only one of them activates the subscription.
    A stale claim is releasable so a crashed worker cannot block a retry.
    """
    now = datetime.utcnow()
    stale_before = now - timedelta(seconds=stale_after_seconds)
    async with async_session() as session:
        result = await session.execute(
            update(Payment)
            .where(Payment.id == payment_id)
            .where(
                or_(
                    Payment.status.in_(("pending", "failed", "canceled")),
                    and_(
                        Payment.status == "processing",
                        Payment.updated_at < stale_before,
                    ),
                )
            )
            .values(status="processing", updated_at=now)
        )
        await session.commit()
        return result.rowcount == 1


async def release_payment_claim(payment_id: int) -> None:
    """Return a failed activation to the pending state for a retry."""
    await update_payment_status(payment_id, status="pending")


async def refund_payment_bonus(payment_id: int) -> int:
    """Atomically refund reserved bonus_spent from a failed/canceled payment."""
    async with async_session() as session:
        res = await session.execute(
            select(Payment.telegram_id, func.coalesce(Payment.bonus_spent, 0)).where(
                Payment.id == payment_id
            )
        )
        row = res.first()
        if not row:
            return 0
        telegram_id, bonus_spent = int(row[0]), int(row[1] or 0)
        if bonus_spent <= 0:
            return 0

        cleared = await session.execute(
            update(Payment)
            .where(Payment.id == payment_id, Payment.bonus_spent == bonus_spent)
            .values(bonus_spent=0, updated_at=datetime.utcnow())
        )
        if cleared.rowcount != 1:
            await session.rollback()
            return 0

        await session.execute(
            update(User)
            .where(User.telegram_id == telegram_id)
            .values(bonus_balance=func.coalesce(User.bonus_balance, 0) + bonus_spent)
        )
        await session.commit()
        return bonus_spent


async def get_payment_by_id(payment_id: int) -> Optional[Payment]:
    async with async_session() as session:
        result = await session.execute(
            select(Payment).where(Payment.id == payment_id)
        )
        return result.scalar_one_or_none()


async def get_payment_by_external_id(external_id: str) -> Optional[Payment]:
    async with async_session() as session:
        result = await session.execute(
            select(Payment).where(Payment.external_id == external_id)
        )
        return result.scalar_one_or_none()


async def get_payments(telegram_id: int) -> List[Payment]:
    async with async_session() as session:
        result = await session.execute(
            select(Payment)
            .where(Payment.telegram_id == telegram_id)
            .order_by(Payment.created_at.desc())
        )
        return list(result.scalars().all())


async def count_payments(status: Optional[str] = None) -> int:
    async with async_session() as session:
        query = select(func.count()).select_from(Payment)
        if status:
            query = query.where(Payment.status == status)
        result = await session.execute(query)
        return int(result.scalar_one() or 0)


# ═══════════════════════════════════════════════════════════════
#  PROMO CODES
# ═══════════════════════════════════════════════════════════════

async def create_promo_code(
    code: str,
    reward_type: str,
    max_uses: int = 1,
    description: Optional[str] = None,
    reward_plan_key: Optional[str] = None,
    reward_days: Optional[int] = None,
    reward_traffic_gb: int = 500,
    expires_at: Optional[datetime] = None,
    created_by: Optional[int] = None,
    bound_telegram_id: Optional[int] = None,
) -> PromoCode:
    async with async_session() as session:
        promo = PromoCode(
            code=code.upper(),
            description=description,
            reward_type=reward_type,
            reward_plan_key=reward_plan_key,
            reward_days=reward_days,
            reward_traffic_gb=reward_traffic_gb,
            max_uses=max_uses,
            used_count=0,
            is_active=True,
            expires_at=expires_at,
            created_by=created_by,
            bound_telegram_id=bound_telegram_id,
        )
        session.add(promo)
        await session.commit()
        await session.refresh(promo)
        return promo


async def get_promo_code(code: str) -> Optional[PromoCode]:
    async with async_session() as session:
        result = await session.execute(
            select(PromoCode).where(PromoCode.code == code.upper())
        )
        return result.scalar_one_or_none()


async def has_user_used_promo(promo_id: int, telegram_id: int) -> bool:
    async with async_session() as session:
        result = await session.execute(
            select(PromoUsage).where(
                PromoUsage.promo_code_id == promo_id,
                PromoUsage.telegram_id == telegram_id,
            )
        )
        return result.scalar_one_or_none() is not None


async def use_promo_code(promo_id: int, telegram_id: int) -> None:
    async with async_session() as session:
        # Record usage
        usage = PromoUsage(promo_code_id=promo_id, telegram_id=telegram_id)
        session.add(usage)
        # Increment counter
        await session.execute(
            update(PromoCode)
            .where(PromoCode.id == promo_id)
            .values(used_count=PromoCode.used_count + 1)
        )
        await session.commit()


async def claim_promo_code(promo_id: int, telegram_id: int) -> Optional[str]:
    """Atomically reserve one promo code use for ``telegram_id``.

    Returns ``None`` on success, or an error key: ``"already_used"``,
    ``"not_found"``, ``"exhausted"``, ``"inactive"``, ``"expired"``, ``"bound"``.
    """
    now = datetime.utcnow()
    already_used_exists = (
        select(PromoUsage.id)
        .where(
            PromoUsage.promo_code_id == promo_id,
            PromoUsage.telegram_id == telegram_id,
        )
        .exists()
    )
    async with async_session() as session:
        claimed = await session.execute(
            update(PromoCode)
            .where(
                PromoCode.id == promo_id,
                PromoCode.is_active.is_(True),
                PromoCode.used_count < PromoCode.max_uses,
                or_(PromoCode.expires_at.is_(None), PromoCode.expires_at > now),
                or_(
                    PromoCode.bound_telegram_id.is_(None),
                    PromoCode.bound_telegram_id == telegram_id,
                ),
                ~already_used_exists,
            )
            .values(used_count=PromoCode.used_count + 1)
        )
        if claimed.rowcount == 1:
            session.add(PromoUsage(promo_code_id=promo_id, telegram_id=telegram_id))
            await session.commit()
            return None

        await session.rollback()
        promo_res = await session.execute(
            select(PromoCode).where(PromoCode.id == promo_id)
        )
        promo = promo_res.scalar_one_or_none()
        if not promo:
            return "not_found"
        if promo.bound_telegram_id and promo.bound_telegram_id != telegram_id:
            return "bound"
        if not promo.is_active:
            return "inactive"
        if promo.expires_at and now > promo.expires_at:
            return "expired"

        existing_res = await session.execute(
            select(PromoUsage.id).where(
                PromoUsage.promo_code_id == promo_id,
                PromoUsage.telegram_id == telegram_id,
            )
        )
        if existing_res.scalar_one_or_none() is not None:
            return "already_used"
        return "exhausted"


async def release_promo_claim(promo_id: int, telegram_id: int) -> None:
    """Undo a promo code reservation if VPN activation failed."""
    async with async_session() as session:
        usage_res = await session.execute(
            select(PromoUsage)
            .where(
                PromoUsage.promo_code_id == promo_id,
                PromoUsage.telegram_id == telegram_id,
            )
            .order_by(PromoUsage.id.desc())
        )
        usage = usage_res.scalars().first()
        if not usage:
            return
        await session.delete(usage)
        await session.execute(
            update(PromoCode)
            .where(PromoCode.id == promo_id, PromoCode.used_count > 0)
            .values(used_count=PromoCode.used_count - 1)
        )
        await session.commit()


async def list_promo_codes(
    active_only: bool = False,
    include_personal: bool = False,
) -> List[PromoCode]:
    async with async_session() as session:
        query = select(PromoCode).order_by(PromoCode.created_at.desc())
        if active_only:
            query = query.where(PromoCode.is_active == True)  # noqa: E712
        if not include_personal:
            # Personal trial codes are created automatically for every new
            # user — keep them out of the admin lists to avoid clutter.
            query = query.where(PromoCode.bound_telegram_id.is_(None))
        result = await session.execute(query)
        return list(result.scalars().all())


async def get_personal_promo(telegram_id: int) -> Optional[PromoCode]:
    """Return the personal (bound) promo code of a user, if any."""
    async with async_session() as session:
        result = await session.execute(
            select(PromoCode)
            .where(PromoCode.bound_telegram_id == telegram_id)
            .order_by(PromoCode.created_at.desc())
        )
        return result.scalars().first()


async def create_trial_promo_code(
    telegram_id: int,
    days: int = 3,
    traffic_gb: int = 500,
) -> PromoCode:
    """Create a one-time personal trial promo bound to a single user."""
    existing = await get_personal_promo(telegram_id)
    if existing:
        return existing

    code = f"TRIAL-{telegram_id}"
    suffix = 0
    while await get_promo_code(code) is not None:
        suffix += 1
        code = f"TRIAL-{telegram_id}-{suffix}"

    return await create_promo_code(
        code=code,
        reward_type="days",
        max_uses=1,
        description=f"Пробный период {days} дн. (персональный)",
        reward_days=days,
        reward_traffic_gb=traffic_gb,
        bound_telegram_id=telegram_id,
    )


async def delete_promo_code(code: str) -> bool:
    async with async_session() as session:
        result = await session.execute(
            select(PromoCode).where(PromoCode.code == code.upper())
        )
        promo = result.scalar_one_or_none()
        if promo:
            await session.delete(promo)
            await session.commit()
            return True
        return False


async def deactivate_promo_code(code: str) -> bool:
    async with async_session() as session:
        result = await session.execute(
            update(PromoCode)
            .where(PromoCode.code == code.upper())
            .values(is_active=False)
        )
        await session.commit()
        return result.rowcount > 0  # type: ignore[union-attr]


# ═══════════════════════════════════════════════════════════════
#  WEB ADMIN & SUBSCRIPTION HELPERS
# ═══════════════════════════════════════════════════════════════

async def get_all_subscriptions(limit: int = 200) -> List[Subscription]:
    async with async_session() as session:
        result = await session.execute(
            select(Subscription)
            .order_by(Subscription.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def get_subscription_by_id(sub_id: int) -> Optional[Subscription]:
    async with async_session() as session:
        result = await session.execute(
            select(Subscription).where(Subscription.id == sub_id)
        )
        return result.scalar_one_or_none()


async def set_subscription_expiry(sub_id: int, expires_at: datetime) -> None:
    async with async_session() as session:
        await session.execute(
            update(Subscription)
            .where(Subscription.id == sub_id)
            .values(
                expires_at=expires_at,
                notified_24h=False,
                notified_10h=False,
                notified_1h=False,
                updated_at=datetime.utcnow(),
            )
        )
        await session.commit()


async def get_all_active_subscriptions() -> List[Subscription]:
    """Return all subscriptions currently marked active in the local DB."""
    async with async_session() as session:
        result = await session.execute(
            select(Subscription).where(Subscription.status == "active")
        )
        return list(result.scalars().all())


async def get_expiring_subscriptions(
    now: datetime,
    max_ahead: timedelta,
) -> List[Subscription]:
    """Return active subscriptions expiring within ``max_ahead`` that still have pending alerts."""
    deadline = now + max_ahead
    async with async_session() as session:
        result = await session.execute(
            select(Subscription).where(
                Subscription.status == "active",
                Subscription.expires_at.is_not(None),
                Subscription.expires_at > now,
                Subscription.expires_at <= deadline,
                or_(
                    Subscription.notified_24h.is_(False),
                    Subscription.notified_24h.is_(None),
                    Subscription.notified_10h.is_(False),
                    Subscription.notified_10h.is_(None),
                    Subscription.notified_1h.is_(False),
                    Subscription.notified_1h.is_(None),
                ),
            )
        )
        return list(result.scalars().all())


async def mark_subscription_notified(
    sub_id: int,
    *,
    notified_24h: bool = False,
    notified_10h: bool = False,
    notified_1h: bool = False,
) -> None:
    """Persist sent expiry notification flags for a subscription."""
    values: dict = {"updated_at": datetime.utcnow()}
    if notified_24h:
        values["notified_24h"] = True
    if notified_10h:
        values["notified_10h"] = True
    if notified_1h:
        values["notified_1h"] = True
    if len(values) == 1:
        return
    async with async_session() as session:
        await session.execute(
            update(Subscription).where(Subscription.id == sub_id).values(**values)
        )
        await session.commit()


async def update_subscription_plan(sub_id: int, plan_key: str) -> None:
    async with async_session() as session:
        await session.execute(
            update(Subscription)
            .where(Subscription.id == sub_id)
            .values(plan_key=plan_key, updated_at=datetime.utcnow())
        )
        await session.commit()


async def update_subscription_url(sub_id: int, subscription_url: str) -> None:
    async with async_session() as session:
        await session.execute(
            update(Subscription)
            .where(Subscription.id == sub_id)
            .values(subscription_url=subscription_url, updated_at=datetime.utcnow())
        )
        await session.commit()


async def get_subscription_by_marzban_username(username: str) -> Optional[Subscription]:
    async with async_session() as session:
        result = await session.execute(
            select(Subscription).where(Subscription.marzban_username == username)
        )
        return result.scalar_one_or_none()


async def find_subscription(
    query: str,
    *,
    allow_username: bool = True,
) -> Optional[Subscription]:
    """Find subscription by subscription_url token/path (and optionally marzban_username)."""
    parsed = parse_subscription_query(query)
    if not parsed or not parsed.token_or_user:
        return None

    token_or_user = parsed.token_or_user

    async with async_session() as session:
        if allow_username:
            # 1. Exact marzban_username
            result = await session.execute(
                select(Subscription)
                .where(Subscription.marzban_username == token_or_user)
                .order_by(Subscription.id.desc())
            )
            sub = result.scalars().first()
            if sub:
                return sub

            # 2. Case-insensitive marzban_username
            result = await session.execute(
                select(Subscription)
                .where(func.lower(Subscription.marzban_username) == token_or_user.lower())
                .order_by(Subscription.id.desc())
            )
            sub = result.scalars().first()
            if sub:
                return sub

        # 3. By subscription_url ending with /<token_or_user> (or exact match),
        # escaping LIKE wildcards so "_" / "%" in tokens match literally.
        escaped = (
            token_or_user.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        )
        result = await session.execute(
            select(Subscription)
            .where(
                or_(
                    Subscription.subscription_url == parsed.raw,
                    Subscription.subscription_url == token_or_user,
                    Subscription.subscription_url.like(f"%/{escaped}", escape="\\"),
                    Subscription.subscription_url.like(f"%/{escaped}/", escape="\\"),
                    Subscription.subscription_url.like(f"%/{escaped}?%", escape="\\"),
                )
            )
            .order_by(Subscription.id.desc())
        )
        sub = result.scalars().first()
        if sub:
            if (
                not allow_username
                and sub.marzban_username
                and sub.marzban_username.lower() == token_or_user.lower()
            ):
                return None
            return sub

        return None


async def get_all_payments(limit: int = 100) -> List[Payment]:
    async with async_session() as session:
        result = await session.execute(
            select(Payment).order_by(Payment.created_at.desc()).limit(limit)
        )
        return list(result.scalars().all())


async def delete_subscription(sub_id: int) -> bool:
    async with async_session() as session:
        result = await session.execute(
            select(Subscription).where(Subscription.id == sub_id)
        )
        sub = result.scalar_one_or_none()
        if sub:
            await session.delete(sub)
            await session.commit()
            return True
        return False


# ═══════════════════════════════════════════════════════════════
#  DEDICATED SERVER LEASE REQUESTS
# ═══════════════════════════════════════════════════════════════

async def create_server_request(
    contact: str,
    country: Optional[str] = None,
    purpose: Optional[str] = None,
    comment: Optional[str] = None,
) -> ServerRequest:
    async with async_session() as session:
        req = ServerRequest(
            contact=contact.strip(),
            country=country.strip() if country else None,
            purpose=purpose.strip() if purpose else None,
            comment=comment.strip() if comment else None,
            status="new",
        )
        session.add(req)
        await session.commit()
        await session.refresh(req)
        return req


async def get_all_server_requests(limit: int = 100) -> List[ServerRequest]:
    async with async_session() as session:
        result = await session.execute(
            select(ServerRequest)
            .order_by(ServerRequest.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())




async def sync_subscription(sub_id: int, changes: dict) -> None:
    async with async_session() as db, db.begin():
        await db.execute(update(Subscription).where(Subscription.id == sub_id).values(**changes))
