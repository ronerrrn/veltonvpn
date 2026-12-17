"""SQLite payment operations shared by web callbacks and the bot."""

from datetime import datetime, timedelta
from typing import List, Optional

from sqlalchemy import and_, func, or_, select, update

from bot.config import TRAFFIC_PACKS
from bot.database.models import Activation, Payment, Subscription, TrafficOrder, User
from sqlalchemy.dialects.sqlite import insert


def async_session():
    # Resolve at call time so the CRUD facade can supply the test session.
    from bot.database import crud
    return crud.async_session()


class InsufficientBonus(ValueError):
    pass


class TrafficUnavailable(ValueError):
    pass


async def traffic_subscription(db, telegram_id, subscription_id=None):
    from bot.database.crud import active_subscription_filter

    query = select(Subscription).join(User, User.telegram_id == Subscription.telegram_id).where(
        Subscription.telegram_id == telegram_id, active_subscription_filter(include_limited=True),
        Subscription.traffic_limit_bytes > 0, User.is_blocked.is_(False),
    )
    if subscription_id is not None:
        query = query.where(Subscription.id == subscription_id)
    return await db.scalar(query.order_by(Subscription.id.desc()).limit(1))


async def create_payment(
    telegram_id: int,
    plan_key: str,
    method: str,
    amount: float,
    currency: str,
    external_id: Optional[str] = None,
    bonus_spent: int = 0,
    status: str = "pending",
    *, traffic_subscription_id: int | None = None,
) -> Payment:
    async with async_session() as session:
        pack = TRAFFIC_PACKS.get(plan_key)
        if pack:
            price = {"XTR": "stars", "RUB": "rub", "USDT": "usd"}.get(currency)
            if method == "bonus":
                valid = (status == "processing" and currency == "RUB" and amount == 0
                         and bonus_spent == pack["rub"])
            elif bonus_spent:
                valid = (status == "pending" and method.startswith("platega_") and currency == "RUB"
                         and amount > 0 and amount + bonus_spent == pack["rub"])
            else:
                valid = status == "pending" and price and amount == float(pack[price])
            if not valid:
                raise ValueError("Invalid traffic order")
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
        await session.flush()
        if pack:
            sub = await traffic_subscription(session, telegram_id, traffic_subscription_id)
            if not sub:
                raise TrafficUnavailable("Нужна действующая подписка с лимитом трафика")
            session.add(TrafficOrder(
                payment_id=payment.id, subscription_id=sub.id,
                traffic_bytes=pack["traffic_gb"] * 1024**3, referral_bonus=pack["bonus"],
            ))
        if status == "processing" and method == "bonus":
            session.add(Activation(payment_id=payment.id))
        await session.commit()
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
        stmt = update(Payment).where(Payment.id == payment_id)
        if status == "canceled":
            # A stale provider response must not supersede a confirmed purchase.
            stmt = stmt.where(Payment.status == "pending")
        await session.execute(stmt.values(**values))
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
    *,
    charge_id: str | None = None,
    recovery: bool = False,
) -> bool:
    """Atomically mark a payment as being activated.

    The web callback and the bot's manual status check run in separate
    processes, so a per-process asyncio lock is not enough. The conditional
    UPDATE guarantees that only one of them activates the subscription.
    A stale claim is releasable so a crashed worker cannot block a retry.
    """
    now = datetime.utcnow()
    stale_before = now - timedelta(seconds=stale_after_seconds)
    stale = and_(
        Payment.status == "processing",
        Payment.updated_at < stale_before,
        Payment.id.in_(select(Activation.payment_id)),
    )
    eligible = stale if recovery else or_(
        Payment.status.in_(("pending", "failed", "canceled")), stale
    )
    values = dict(status="processing", updated_at=now)
    if charge_id:
        values["telegram_charge_id"] = charge_id
    async with async_session() as session, session.begin():
        result = await session.execute(
            update(Payment).where(Payment.id == payment_id, eligible).values(**values)
        )
        if result.rowcount != 1:
            return False
        # A durable queue marker distinguishes new purchases from legacy processing rows.
        await session.execute(
            insert(Activation).values(payment_id=payment_id).on_conflict_do_nothing()
        )
        return True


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


async def get_payments(
    telegram_id: int, *, status: Optional[str] = None, limit: Optional[int] = None
) -> List[Payment]:
    async with async_session() as session:
        query = select(Payment).where(Payment.telegram_id == telegram_id)
        if status is not None:
            query = query.where(Payment.status == status)
        if limit is not None:
            query = query.limit(limit)
        result = await session.execute(query.order_by(Payment.created_at.desc()))
        return list(result.scalars().all())


async def count_payments(status: Optional[str] = None) -> int:
    async with async_session() as session:
        query = select(func.count()).select_from(Payment)
        if status:
            query = query.where(Payment.status == status)
        result = await session.execute(query)
        return int(result.scalar_one() or 0)

async def get_all_payments(limit: int = 100) -> List[Payment]:
    async with async_session() as session:
        result = await session.execute(
            select(Payment).order_by(Payment.created_at.desc()).limit(limit)
        )
        return list(result.scalars().all())
