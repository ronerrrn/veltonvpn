"""VelTon VPN — Subscription activation shared by bot and web payments."""

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from bot.config import PLANS, get_total_traffic_bytes
from bot.database import crud
from bot.services.fulfillment import fulfill, fulfill_traffic
from bot.services.marzban import marzban
from bot.services.referral import reward_referral_for_payment
from bot.utils.helpers import format_bytes, generate_vpn_username


@dataclass
class ActivationResult:
    """Details of a created or extended subscription."""

    created: bool
    plan_key: str
    plan_name: str
    days: int
    traffic_bytes: int
    expires_at: datetime
    subscription_url: str
    marzban_username: str
    bonus_days: int = 0


async def activate_subscription(
    telegram_id: int,
    plan_key: str,
    tg_username: Optional[str] = None,
    payment_id: Optional[int] = None,
) -> ActivationResult:
    """Create a new subscription or extend the active one.

    This is the single activation path used by all payment providers so a
    successful payment always behaves the same regardless of where it was made.
    """
    if plan_key.startswith("traffic"):
        if payment_id is None:
            raise ValueError("A confirmed traffic payment is required")
        job, order = await fulfill_traffic(payment_id, telegram_id, plan_key)
        await reward_referral_for_payment(
            telegram_id, payment_id, plan_key, traffic_bonus=order.referral_bonus
        )
        return ActivationResult(
            created=False, plan_key=plan_key, plan_name=f"Трафик +{order.traffic_bytes // 1024**3} ГБ",
            days=0, traffic_bytes=order.traffic_bytes,
            expires_at=datetime.fromtimestamp(job.expiry, timezone.utc).replace(tzinfo=None),
            subscription_url="", marzban_username=job.username,
        )
    plan = PLANS[plan_key]
    total_traffic = get_total_traffic_bytes(plan_key)
    if payment_id is not None:
        job = await fulfill(payment_id, telegram_id, plan_key, plan["days"], total_traffic)
        await reward_referral_for_payment(telegram_id, payment_id, plan_key)
        return ActivationResult(
            created=job.created, plan_key=plan_key, plan_name=plan["name"],
            days=plan["days"], traffic_bytes=total_traffic,
            expires_at=datetime.fromtimestamp(job.expiry, timezone.utc).replace(tzinfo=None),
            subscription_url=job.url, marzban_username=job.username,
        )

    existing = await crud.get_active_subscription(telegram_id)

    if existing:
        new_expires = await extend_subscription(existing, plan["days"], total_traffic, plan_key)

        sub_url = (
            await marzban.get_subscription_url(existing.marzban_username)
            or existing.subscription_url
            or ""
        )
        if sub_url and sub_url != existing.subscription_url:
            await crud.update_subscription_url(existing.id, sub_url)

        return ActivationResult(
            created=False,
            plan_key=plan_key,
            plan_name=plan["name"],
            days=plan["days"],
            traffic_bytes=total_traffic,
            expires_at=new_expires,
            subscription_url=sub_url,
            marzban_username=existing.marzban_username,
        )

    sub = await create_grant(telegram_id, plan_key, plan["days"], total_traffic, tg_username)
    expires_at, sub_url, vpn_username = sub.expires_at, sub.subscription_url, sub.marzban_username

    return ActivationResult(
        created=True,
        plan_key=plan_key,
        plan_name=plan["name"],
        days=plan["days"],
        traffic_bytes=total_traffic,
        expires_at=expires_at,
        subscription_url=sub_url,
        marzban_username=vpn_username,
    )


def format_activation_message(result: ActivationResult) -> str:
    """Human-readable Telegram message after a successful payment."""
    if result.plan_key.startswith("traffic"):
        return f"✅ <b>{result.plan_name}</b>\nСрок подписки не изменился."
    title = "🎉 <b>Velton подключён!</b>" if result.created else "✅ <b>Подписка продлена!</b>"
    lines = [
        title,
        "",
        f"Тариф: {result.plan_name}",
        f"📅 Действует до: {result.expires_at.strftime('%d.%m.%Y')}",
        f"📊 Трафик: {format_bytes(result.traffic_bytes)}",
    ]
    if result.bonus_days:
        lines.append(f"🎁 +{result.bonus_days} дн. за приглашённых друзей")
    lines += [
        "",
        "🔗 <b>Ссылка подписки</b> (скопируй и вставь в Happ):",
        f"<code>{result.subscription_url}</code>",
    ]
    if result.created:
        lines += ["", "📱 Отправь /howto, чтобы узнать, как подключить."]
    return "\n".join(lines)


async def recover_payments():
    """Retry confirmed payments or reserved bonus purchases after worker interruption."""
    from loguru import logger
    from sqlalchemy import select
    from bot.database.models import Activation, Payment

    async with crud.async_session() as db:
        ids = list(await db.scalars(select(Payment.id).join(Activation, Activation.payment_id == Payment.id).where(
            Payment.status == "processing",
            Payment.updated_at < datetime.utcnow() - timedelta(minutes=10),
        )))
    for payment_id in ids:
        try:
            if not await crud.claim_payment_for_activation(payment_id, recovery=True):
                continue
            payment = await crud.get_payment_by_id(payment_id)
            await activate_subscription(payment.telegram_id, payment.plan_key, payment_id=payment_id)
            await crud.update_payment_status(payment_id, "paid")
        except Exception:
            logger.exception("Failed to recover payment {}", payment_id)


async def extend_subscription(sub, days: int, traffic: int = 0, plan_key=None) -> datetime:
    """Apply a manual grant and store the actual Marzban response atomically."""
    remote = await marzban.extend_user(
        username=sub.marzban_username, extra_days=days, extra_traffic_bytes=traffic
    )
    expires = datetime.fromtimestamp(remote["expire"], timezone.utc).replace(tzinfo=None)
    await crud.sync_subscription(sub.id, dict(
        expires_at=expires, plan_key=plan_key or sub.plan_key,
        traffic_limit_bytes=remote["data_limit"], status="active",
        notified_24h=False, notified_10h=False, notified_1h=False,
    ))
    return expires


async def create_grant(telegram_id, plan_key, days, traffic, tg_username=None, note="VelTon"):
    """Register a manual or promotional grant only after Marzban confirms creation."""
    username = generate_vpn_username(telegram_id, tg_username)
    if await crud.get_subscription_by_marzban_username(username):
        # A previous grant under this Telegram name may have expired.
        username = f"VelTonVPN_{secrets.token_hex(10)}"
    remote = await marzban.create_user(
        username=username, days=days, traffic_bytes=traffic, note=note,
    )
    expires = datetime.fromtimestamp(remote["expire"], timezone.utc).replace(tzinfo=None)
    url = (remote.get("subscription_url") or "").strip()
    if not url.startswith(("https://", "http://")):
        url = await marzban.get_subscription_url(username) or url
    return await crud.create_subscription(
        telegram_id=telegram_id, marzban_username=username, plan_key=plan_key,
        subscription_url=url, traffic_limit_bytes=remote.get("data_limit", traffic),
        expires_at=expires,
    )
