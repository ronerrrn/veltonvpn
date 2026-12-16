"""First-start trial. No payment, referral reward or promo redemption is involved."""

import asyncio
from datetime import datetime, timezone
from weakref import WeakValueDictionary

from sqlalchemy import select, update

from bot.database import crud
from bot.database.models import Payment, Subscription, TrialGrant, User
from bot.services.marzban import marzban
from bot.utils.helpers import format_subscription_url, parse_subscription_query


TRIAL_DAYS = 3
TRIAL_GB = 500 * TRIAL_DAYS // 30
_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()


async def _has_history(db, telegram_id: int) -> bool:
    # A user may have already purchased access in the Mini App before /start.
    return await db.scalar(select(
        select(Subscription.id).filter_by(telegram_id=telegram_id).exists()
        | select(Payment.id).where(
            Payment.telegram_id == telegram_id, Payment.status.in_(("paid", "processing")),
        ).exists()
    ))


async def activate_trial(telegram_id: int) -> Subscription | None:
    """Issue a single grant, retrying with the same identity after an interruption."""
    async with _locks.setdefault(telegram_id, asyncio.Lock()):
        async with crud.async_session() as db, db.begin():
            user = await db.scalar(select(User).filter_by(telegram_id=telegram_id))
            if not user or not user.pending_trial_username or user.is_blocked:
                return None
            username = user.pending_trial_username
            previous_purchase = await _has_history(db, telegram_id)
            if previous_purchase:
                user.pending_trial_username = None
        if previous_purchase:
            await remove_unused_trial(telegram_id, username)
            return None

        # Do not keep a SQLite write transaction open while talking to Marzban.
        marker = f"VelTon trial {telegram_id}"
        try:
            remote = await marzban.create_user(
                username=username, days=TRIAL_DAYS, traffic_bytes=TRIAL_GB * 1024**3, note=marker,
            )
        except Exception:
            # The panel may have committed the previous request before a timeout.
            remote = await marzban.get_user(username)
            if not remote or remote.get("note") != marker:
                raise

        expiry = datetime.fromtimestamp(remote["expire"], timezone.utc).replace(tzinfo=None)
        url = format_subscription_url(remote.get("subscription_url")) or await marzban.get_subscription_url(username)
        parsed = parse_subscription_query(url or "")
        if not parsed or parsed.token_or_user.lower() == username.lower():
            raise RuntimeError("Marzban did not provide a trial subscription link")

        async with crud.async_session() as db, db.begin():
            # Consume eligibility and save the subscription in a single transaction.
            claimed = await db.execute(update(User).where(
                User.telegram_id == telegram_id, User.pending_trial_username == username,
            ).values(pending_trial_username=None))
            lost_race = not claimed.rowcount or await _has_history(db, telegram_id)
            if expiry <= datetime.utcnow() or remote.get("status", "active") != "active":
                return None
            if not lost_race:
                db.add(TrialGrant(telegram_id=telegram_id))
                sub = Subscription(
                    telegram_id=telegram_id, marzban_username=username, plan_key="trial",
                    subscription_url=url, expires_at=expiry, status="active",
                    traffic_limit_bytes=remote.get("data_limit") or TRIAL_GB * 1024**3,
                )
                db.add(sub)
                return sub

        await remove_unused_trial(telegram_id, username)
        return None


async def remove_unused_trial(telegram_id: int, username: str) -> bool:
    if await crud.get_subscription_by_marzban_username(username):
        return False
    try:
        remote = await marzban.get_user(username)
        if not remote or remote.get("note") != f"VelTon trial {telegram_id}":
            return False
        await marzban.delete_user(username)
        return True
    except Exception:
        from loguru import logger
        logger.exception("Could not remove unused trial for {}", telegram_id)
        return False
