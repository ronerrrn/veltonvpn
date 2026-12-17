"""VelTon VPN Bot — Main entry point."""

import asyncio
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from loguru import logger

from bot.config import settings
from bot.database import init_db
from bot.handlers import channel_gate, start, subscription, advertiser, admin, feedback
from bot.services.expiry_notifier import expiry_notification_loop
from bot.services.operations import operations_loop
from bot.utils.status_messages import consume_startup_message, pick_shutdown_message

_tasks: list[asyncio.Task] = []


# ── Logging ──────────────────────────────────────────────────

logger.remove()
logger.add(
    sys.stdout,
    format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | {message}",
    level="INFO", diagnose=False, backtrace=False,
)
logger.add(
    "logs/velton_{time:YYYY-MM-DD}.log",
    rotation="1 day",
    retention="30 days",
    level="DEBUG", diagnose=False, backtrace=False,
)


async def on_startup(bot: Bot) -> None:
    """Actions on bot startup."""
    logger.info("🚀 VelTon VPN Bot starting...")

    # Init database
    await init_db()
    logger.info("✅ Database initialized")

    # Set bot commands menu
    await bot.set_my_commands(start.BOT_COMMANDS)
    logger.info("✅ Bot commands set")

    # Check Marzban connection
    from bot.services.marzban import marzban

    if await marzban.health_check():
        logger.info("✅ Marzban connection OK")
    else:
        logger.warning("⚠️ Marzban connection FAILED — check settings")

    # Start background expiry notifications
    _tasks.extend(asyncio.create_task(job(bot)) for job in (expiry_notification_loop, operations_loop))

    # Notify admins
    startup_text = consume_startup_message()
    for admin_id in settings.admin_ids:
        try:
            await bot.send_message(
                admin_id,
                f"🟢 <b>{startup_text}</b>",
                parse_mode="HTML",
            )
        except Exception:
            pass

    logger.info("✅ Bot is ready!")


async def on_shutdown(bot: Bot) -> None:
    """Actions on bot shutdown."""
    logger.info("🔴 VelTon VPN Bot shutting down...")
    for task in _tasks:
        task.cancel()
    await asyncio.gather(*_tasks, return_exceptions=True)
    _tasks.clear()
    shutdown_text = pick_shutdown_message()
    for admin_id in settings.admin_ids:
        try:
            await bot.send_message(
                admin_id,
                f"🔴 <b>{shutdown_text}</b>",
                parse_mode="HTML",
            )
        except Exception:
            pass


async def main() -> None:
    """Start the bot."""
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    dp = Dispatcher(storage=MemoryStorage())

    # Register startup/shutdown hooks
    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    if settings.required_channel_enabled:
        gate = channel_gate.ChannelGate()
        dp.message.middleware(gate)
        dp.callback_query.middleware(gate)
        dp.pre_checkout_query.middleware(gate)
        dp.include_router(channel_gate.router)

    # Register routers
    dp.include_router(feedback.router)
    dp.include_router(start.router)
    dp.include_router(subscription.router)
    dp.include_router(advertiser.router)
    dp.include_router(admin.router)

    # Start polling
    logger.info("Starting polling...")
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
