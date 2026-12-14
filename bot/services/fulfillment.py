"""Recover a paid subscription after a timeout without adding days twice."""

import secrets
import time
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from bot.database import crud
from bot.database.models import Activation, Payment, Subscription
from bot.services.marzban import marzban


async def reserve(payment_id, telegram_id, plan_key):
    async with crud.async_session() as db, db.begin():
        payment = await db.get(Payment, payment_id)
        if not payment or (payment.telegram_id, payment.plan_key) != (telegram_id, plan_key):
            raise ValueError("Payment does not match subscription")
        try:
            await db.execute(
                update(Activation).where(
                    Activation.payment_id == payment_id, Activation.owner.is_(None),
                    Activation.expiry.is_(None),
                ).values(owner=telegram_id)
            )
        except IntegrityError as exc:
            raise RuntimeError("Another purchase awaits reconciliation") from exc
        job = await db.get(Activation, payment_id)
        if job is None or payment.status not in {"processing", "paid"}:
            raise ValueError("Payment has not been confirmed")
        return job


async def prepare(job, days, traffic):
    sub = await crud.get_active_subscription(job.owner)
    now = int(time.time())
    if sub:
        name = sub.marzban_username
        remote = await marzban.get_user(name)
        if not remote:
            raise RuntimeError("Cannot determine current Marzban limits")
        now = max(now, remote.get("expire") or 0)
        traffic += remote.get("data_limit") or 0
    else:
        # Keep the identifier stable across retries and independent of Telegram renames.
        name = f"VelTonVPN_{secrets.token_hex(10)}"

    async with crud.async_session() as db, db.begin():
        target = await db.get(Activation, job.payment_id)
        if target.expiry is None:
            target.created = sub is None
            target.username = name
            target.expiry = now + days * 86400
            target.traffic = traffic
        return target


async def finish(job, plan_key, url):
    async with crud.async_session() as db, db.begin():
        target = await db.get(Activation, job.payment_id)
        if target.owner is None:
            return target
        sub = await db.scalar(select(Subscription).filter_by(marzban_username=job.username))
        if sub is None:
            sub = Subscription(telegram_id=job.owner, marzban_username=job.username)
            db.add(sub)
        if sub.telegram_id != job.owner:
            raise ValueError("Subscription owner mismatch")
        sub.plan_key = plan_key
        sub.expires_at = datetime.fromtimestamp(job.expiry, timezone.utc).replace(tzinfo=None)
        sub.status = "active"
        sub.traffic_limit_bytes = job.traffic
        sub.notified_24h = sub.notified_10h = sub.notified_1h = False
        target.url = sub.subscription_url = url or sub.subscription_url or ""
        target.owner = None
        return target


async def fulfill(payment_id, telegram_id, plan_key, days, traffic):
    job = await reserve(payment_id, telegram_id, plan_key)
    if job.owner is None:
        return job
    if job.expiry is None:
        job = await prepare(job, days, traffic)
    if job.created:
        marker = f"VelTon payment {payment_id}"
        remote = await marzban.get_user(job.username)
        if remote is None:
            await marzban.create_user(
                username=job.username, days=days, traffic_bytes=job.traffic,
                note=marker, expire_at=job.expiry,
            )
        elif remote.get("note") != marker:
            raise ValueError("Unexpected Marzban account")
    else:
        await marzban.modify_user(job.username, {
            "expire": job.expiry, "data_limit": job.traffic, "status": "active",
        })
    url = await marzban.get_subscription_url(job.username)
    return await finish(job, plan_key, url)
