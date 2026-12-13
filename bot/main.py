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
from bot.handlers import start, subscription, advertiser, admin
from bot.services.expiry_notifier import expiry_notification_loop
from bot.utils.status_messages import consume_startup_message, pick_shutdown_message

_expiry_task: asyncio.Task | None = None


# ── Logging ──────────────────────────────────────────────────

logger.remove()
logger.add(
    sys.stdout,
    format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | {message}",
    level="INFO",
)
logger.add(
    "logs/velton_{time:YYYY-MM-DD}.log",
    rotation="1 day",
    retention="30 days",
    level="DEBUG",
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
    global _expiry_task
    _expiry_task = asyncio.create_task(expiry_notification_loop(bot))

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
    global _expiry_task
    if _expiry_task and not _expiry_task.done():
        _expiry_task.cancel()
        try:
            await _expiry_task
        except asyncio.CancelledError:
            pass
        _expiry_task = None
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

    # Register routers
    dp.include_router(start.router)
    dp.include_router(subscription.router)
    dp.include_router(advertiser.router)
    dp.include_router(admin.router)

    # Start polling
    logger.info("Starting polling...")
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
