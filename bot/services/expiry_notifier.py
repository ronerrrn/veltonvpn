"""Background notifier for upcoming subscription expirations."""

import asyncio
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Optional

from loguru import logger

from bot.database import crud
from bot.database.models import Subscription
from bot.services.marzban import marzban
from bot.services.subscription_lookup import sync_sub_from_marzban_data

if TYPE_CHECKING:
    from aiogram import Bot

_MAX_LOOKAHEAD = timedelta(hours=24)

_THRESHOLDS = (
    (
        timedelta(hours=1),
        "notified_1h",
        "🔴 <b>Подписка истекает меньше чем через час!</b>",
        "Продлите подписку прямо сейчас, чтобы сохранить подключение.",
        {"notified_24h": True, "notified_10h": True, "notified_1h": True},
    ),
    (
        timedelta(hours=10),
        "notified_10h",
        "⚠️ <b>До окончания подписки осталось меньше 10 часов</b>",
        "Нажмите кнопку ниже, чтобы продлить доступ.",
        {"notified_24h": True, "notified_10h": True},
    ),
    (
        timedelta(hours=24),
        "notified_24h",
        "⏳ <b>Подписка истекает через 1 день</b>",
        "Продлите подписку заранее, чтобы VPN не отключился.",
        {"notified_24h": True},
    ),
)


def _format_delta(delta: timedelta) -> str:
    total_seconds = max(0, int(delta.total_seconds()))
    days, rem = divmod(total_seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days > 0:
        return f"{days}д {hours}ч"
    if hours > 0:
        return f"{hours}ч {minutes}м"
    return f"{max(1, minutes)}м"


def _pick_notification(sub: Subscription, now: datetime) -> Optional[tuple[str, dict[str, bool]]]:
    """Return ``(message_html, flags_to_mark)`` if a threshold should fire now."""
    if not sub.expires_at:
        return None
    remaining = sub.expires_at - now
    if remaining.total_seconds() <= 0:
        return None

    for limit, flag_name, headline, footer, flags_to_mark in _THRESHOLDS:
        if remaining <= limit:
            if getattr(sub, flag_name, False):
                return None
            expires_str = sub.expires_at.strftime("%d.%m.%Y %H:%M")
            text = (
                f"{headline}\n\n"
                f"Осталось: <b>{_format_delta(remaining)}</b>\n"
                f"Дата окончания: <b>{expires_str} UTC</b>\n\n"
                f"{footer}"
            )
            return text, flags_to_mark

    return None


async def sync_subscriptions_from_marzban() -> None:
    """Sync local active subscriptions with Marzban so manual panel edits take effect."""
    try:
        users = await marzban.get_users()
    except Exception as exc:
        logger.debug(f"Skipping Marzban sync in expiry notifier: {exc}")
        return

    if not users:
        return

    by_username = {
        str(u.get("username") or "").strip(): u
        for u in users
        if u.get("username")
    }
    if not by_username:
        return

    active_subs = await crud.get_all_active_subscriptions()
    from bot.services.traffic import record_usage
    try:
        await record_usage(active_subs, by_username)
    except Exception:
        logger.exception("Could not save traffic snapshots")
    for sub in active_subs:
        m_user = by_username.get(sub.marzban_username)
        if m_user:
            await sync_sub_from_marzban_data(sub, m_user)


async def check_expiring_subscriptions(bot: "Bot", now: Optional[datetime] = None) -> int:
    """Check active subscriptions and send 24h / 10h / 1h expiry reminders.

    Returns the number of notifications successfully sent.
    """
    from bot.keyboards.inline import pay_miniapp_kb

    await sync_subscriptions_from_marzban()
    current_time = now or datetime.utcnow()
    subs = await crud.get_expiring_subscriptions(current_time, _MAX_LOOKAHEAD)
    sent_count = 0

    for sub in subs:
        picked = _pick_notification(sub, current_time)
        if not picked:
            continue

        text, flags = picked
        try:
            await bot.send_message(
                chat_id=sub.telegram_id,
                text=text,
                parse_mode="HTML",
                reply_markup=pay_miniapp_kb(),
            )
            await crud.mark_subscription_notified(sub.id, **flags)
            sent_count += 1
        except Exception as exc:
            if type(exc).__name__ in ("TelegramForbiddenError", "TelegramBadRequest"):
                logger.warning(
                    f"Cannot send expiry notice to {sub.telegram_id} (sub={sub.id}): {exc}"
                )
                await crud.mark_subscription_notified(sub.id, **flags)
            else:
                logger.error(
                    f"Failed to send expiry notice to {sub.telegram_id} (sub={sub.id}): {exc}"
                )

    return sent_count


async def expiry_notification_loop(bot: "Bot", interval_seconds: int = 300) -> None:
    """Periodically check for expiring subscriptions until cancelled."""
    logger.info("⏰ Expiry notification loop started")
    try:
        while True:
            try:
                from bot.services.activation import recover_payments
                await recover_payments()
            except Exception:
                logger.exception("Payment recovery failed")
            try:
                sent = await check_expiring_subscriptions(bot)
                if sent:
                    logger.info(f"📨 Sent {sent} expiry notification(s)")
            except Exception as exc:
                logger.error(f"Expiry notification check error: {exc}")
            await asyncio.sleep(interval_seconds)
    except asyncio.CancelledError:
        logger.info("⏰ Expiry notification loop stopped")
        raise
