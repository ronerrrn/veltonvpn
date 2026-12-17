"""VelTon VPN — cached Telegram bot identity helpers."""

import asyncio
from time import monotonic
from typing import Optional

import aiohttp
from loguru import logger

from bot.config import settings

_cached_username: Optional[str] = None
_refresh: asyncio.Task | None = None
_retry_after = 0.0


async def get_bot_username(*, background: bool = False) -> str:
    """Return the bot's real @username, cached after the first successful call.

    Falls back to ``settings.bot_username`` when the Bot API is unavailable so
    referral links never end up pointing at a hardcoded username.
    """
    global _cached_username, _refresh, _retry_after
    if _cached_username:
        return _cached_username

    if background:
        if (settings.bot_token and monotonic() >= _retry_after
                and (_refresh is None or _refresh.done())):
            _retry_after = monotonic() + 60
            _refresh = asyncio.create_task(get_bot_username())
        return settings.bot_username

    if settings.bot_token:
        try:
            url = f"https://api.telegram.org/bot{settings.bot_token}/getMe"
            timeout = aiohttp.ClientTimeout(total=3)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url, allow_redirects=False) as resp:
                    data = await resp.json(content_type=None)
            if resp.status == 200 and data.get("ok"):
                username = (data.get("result") or {}).get("username")
                if username:
                    _cached_username = username
                    return username
            logger.warning("getMe returned an unexpected response (HTTP {})", resp.status)
        except Exception as exc:
            logger.warning("Failed to resolve bot username: {}", type(exc).__name__)

    return settings.bot_username


async def stop_username_refresh() -> None:
    global _refresh, _retry_after
    if _refresh is not None:
        _refresh.cancel()
        await asyncio.gather(_refresh, return_exceptions=True)
        _refresh = None
    _retry_after = 0.0
