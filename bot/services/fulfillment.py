"""Recover a paid subscription after a timeout without adding days twice."""

import asyncio
import secrets
import time
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from bot.database import crud
from bot.database.models import Activation, Payment, Subscription, TrafficOrder, User
from bot.services.marzban import marzban


class PurchaseBusy(RuntimeError):
    pass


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
            raise PurchaseBusy("Another purchase awaits reconciliation") from exc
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


async def fulfill_traffic(payment_id, telegram_id, plan_key):
    """Reuse the durable owner lock shared with subscription renewals."""
    for attempt in range(6):
        try:
            job = await reserve(payment_id, telegram_id, plan_key)
            break
        except PurchaseBusy:
            if attempt == 5:
                raise  # The confirmed payment stays in the recovery queue.
            await asyncio.sleep(0.1 * (attempt + 1))

    async with crud.async_session() as db:
        order = await db.get(TrafficOrder, payment_id)
        if not order:
            raise ValueError("Missing traffic order")
        if job.owner is None:
            return job, order
        sub = await db.get(Subscription, order.subscription_id)
        if sub is None or sub.telegram_id != telegram_id:
            raise ValueError("Traffic subscription mismatch")
        blocked = await db.scalar(select(User.is_blocked).where(User.telegram_id == telegram_id))

    name = sub.marzban_username
    remote = await marzban.get_user(name)
    if not remote or not remote.get("data_limit") or not remote.get("status"):
        raise RuntimeError("Cannot determine current Marzban limits")
    current = int(remote["data_limit"])
    if job.traffic is None:
        # Persist an absolute target BEFORE the network write. A timeout can
        # mean the panel applied the change and only the response was lost.
        async with crud.async_session() as db, db.begin():
            await db.execute(update(Activation).where(
                Activation.payment_id == payment_id, Activation.owner == telegram_id,
                Activation.traffic.is_(None),
            ).values(username=name, created=False, expiry=remote.get("expire") or 0,
                     traffic=current + order.traffic_bytes))
            job = await db.get(Activation, payment_id)
    if job.username != name or current not in (job.traffic, job.traffic - order.traffic_bytes):
        raise RuntimeError("Traffic target changed externally, reconciliation required")

    changes = {}
    if current != job.traffic:
        changes["data_limit"] = job.traffic
    # Late payments still credit the original account. Never change its expiry,
    # credentials, traffic counters or an administrative suspension.
    valid = (blocked is False and sub.status in {"active", "limited"}
             and (not sub.expires_at or sub.expires_at > datetime.utcnow())
             and "expire" in remote and (not remote["expire"] or remote["expire"] > time.time()))
    if remote["status"] == "limited" and remote.get("used_traffic", 0) < job.traffic:
        if not valid:
            raise RuntimeError("Cannot safely lift traffic restriction")
        changes["status"] = "active"
    if changes:
        remote = await marzban.modify_user(name, changes)
    if not remote or remote.get("data_limit") != job.traffic or not remote.get("status"):
        raise RuntimeError("Unconfirmed traffic update")
    if changes.get("status") and remote["status"] == "limited":
        raise RuntimeError("Traffic restriction still in place")

    async with crud.async_session() as db, db.begin():
        saved = await db.get(Subscription, order.subscription_id)
        target = await db.get(Activation, payment_id)
        if target.owner is not None:
            saved.traffic_limit_bytes = job.traffic
            if saved.status in {"active", "limited"}:
                if remote["status"] in {"disabled", "expired"} or valid:
                    saved.status = remote["status"]
            target.owner = None
        return target, order
