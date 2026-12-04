"""VelTon VPN Bot — CRUD operations."""

from datetime import datetime, timedelta
from typing import Optional, List
import secrets

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from bot.database import async_session
from bot.database.models import Payment, PromoCode, PromoUsage, ServerRequest, Subscription, User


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
            user.username = username
            user.first_name = first_name
            user.last_name = last_name
            await session.commit()

        return user


async def get_user(telegram_id: int) -> Optional[User]:
    async with async_session() as session:
        result = await session.execute(
            select(User).where(User.telegram_id == telegram_id)
        )
        return result.scalar_one_or_none()


async def get_user_by_referral(code: str) -> Optional[User]:
    async with async_session() as session:
        result = await session.execute(
            select(User).where(User.referral_code == code)
        )
        return result.scalar_one_or_none()


async def count_referrals(telegram_id: int) -> int:
    async with async_session() as session:
        result = await session.execute(
            select(User).where(User.referred_by == telegram_id)
        )
        return len(result.scalars().all())


async def get_all_users() -> List[User]:
    async with async_session() as session:
        result = await session.execute(select(User))
        return list(result.scalars().all())


async def count_users() -> int:
    async with async_session() as session:
        result = await session.execute(select(User))
        return len(result.scalars().all())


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
            select(Subscription).where(Subscription.status == "active")
        )
        return len(result.scalars().all())


# ═══════════════════════════════════════════════════════════════
#  PAYMENTS
# ═══════════════════════════════════════════════════════════════

async def create_payment(
    telegram_id: int,
    plan_key: str,
    method: str,
    amount: float,
    currency: str,
    external_id: Optional[str] = None,
) -> Payment:
    async with async_session() as session:
        payment = Payment(
            telegram_id=telegram_id,
            plan_key=plan_key,
            method=method,
            amount=amount,
            currency=currency,
            external_id=external_id,
            status="pending",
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
        query = select(Payment)
        if status:
            query = query.where(Payment.status == status)
        result = await session.execute(query)
        return len(result.scalars().all())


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


async def list_promo_codes(active_only: bool = False) -> List[PromoCode]:
    async with async_session() as session:
        query = select(PromoCode).order_by(PromoCode.created_at.desc())
        if active_only:
            query = query.where(PromoCode.is_active == True)  # noqa: E712
        result = await session.execute(query)
        return list(result.scalars().all())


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
            .values(expires_at=expires_at, updated_at=datetime.utcnow())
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


async def find_subscription(query: str) -> Optional[Subscription]:
    """Find subscription by token in subscription_url, marzban_username, or telegram_id."""
    clean_query = query.strip()
    if not clean_query:
        return None

    async with async_session() as session:
        # 1. By marzban_username
        result = await session.execute(
            select(Subscription).where(Subscription.marzban_username == clean_query)
        )
        sub = result.scalar_one_or_none()
        if sub:
            return sub

        # 2. By subscription_url containing query (e.g. token).
        # Marzban tokens contain "_" and "-" — escape LIKE wildcards so a token
        # cannot accidentally match a different subscription.
        escaped = (
            clean_query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        )
        result = await session.execute(
            select(Subscription).where(
                Subscription.subscription_url.like(f"%{escaped}%", escape="\\")
            )
        )
        sub = result.scalar_one_or_none()
        if sub:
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


