"""Small Telegram Bot API helpers for messages sent outside aiogram handlers."""

from typing import Any, Dict, Optional

import aiohttp
from loguru import logger

from bot.config import settings


async def send_message(
    chat_id: int,
    text: str,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> bool:
    """Send an HTML message via Bot API without importing aiogram."""
    if not settings.bot_token:
        logger.error("Cannot send Telegram message: BOT_TOKEN is empty")
        return False

    url = f"https://api.telegram.org/bot{settings.bot_token}/sendMessage"
    payload: Dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup

    try:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(url, json=payload, allow_redirects=False) as resp:
                data = await resp.json(content_type=None)
                if resp.status != 200 or not data.get("ok"):
                    logger.error(
                        f"Telegram sendMessage failed for {chat_id}: "
                        f"HTTP {resp.status}, {data}"
                    )
                    return False
                return True
    except Exception as exc:
        logger.error(f"Telegram sendMessage error for {chat_id}: {exc}")
        return False


async def notify_admins(text: str) -> None:
    """Send a service message to every configured admin."""
    for admin_id in settings.admin_ids:
        await send_message(admin_id, text)
