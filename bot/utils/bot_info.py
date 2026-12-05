"""VelTon VPN — cached Telegram bot identity helpers."""

from typing import Optional

import aiohttp
from loguru import logger

from bot.config import settings

_cached_username: Optional[str] = None


async def get_bot_username() -> str:
    """Return the bot's real @username, cached after the first successful call.

    Falls back to ``settings.bot_username`` when the Bot API is unavailable so
    referral links never end up pointing at a hardcoded username.
    """
    global _cached_username
    if _cached_username:
        return _cached_username

    if settings.bot_token:
        try:
            url = f"https://api.telegram.org/bot{settings.bot_token}/getMe"
            timeout = aiohttp.ClientTimeout(total=10)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url) as resp:
                    data = await resp.json(content_type=None)
            if resp.status == 200 and data.get("ok"):
                username = (data.get("result") or {}).get("username")
                if username:
                    _cached_username = username
                    return username
            logger.warning(f"getMe returned an unexpected response: {data}")
        except Exception as exc:
            logger.warning(f"Failed to resolve bot username: {exc}")

    return settings.bot_username
