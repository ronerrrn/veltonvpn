"""Shared membership cache. Network calls never hold a SQLite transaction."""
import asyncio
from enum import Enum
from time import time
from weakref import WeakValueDictionary

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramNetworkError, TelegramRetryAfter, TelegramServerError
from loguru import logger
from sqlalchemy import update
from sqlalchemy.dialects.sqlite import insert

from bot.config import settings
from bot.database import crud
from bot.database.models import ChannelMembership as Membership

GRACE_SECONDS = 300
RETRY_SECONDS = 3
_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()


class Access(Enum):
    ALLOWED = "allowed"
    REQUIRED = "Подпишись на канал и нажми «Проверить подписку»."
    UNAVAILABLE = "Не удалось проверить подписку. Попробуй ещё раз через несколько секунд."
    LIMITED = "Подожди несколько секунд перед повторной проверкой."


def is_member(member) -> bool:
    return member.status in {"member", "administrator", "creator"} or (
        member.status == "restricted" and member.is_member
    )


def _row(uid: int):
    return update(Membership).filter_by(channel=settings.channel_handle, telegram_id=uid)


async def _read(uid: int):
    async with crud.async_session() as db:
        return await db.get(Membership, (settings.channel_handle, uid))


def _cached(row, now: float, grace: int = 0):
    if not row or row.subscribed is None:
        return None
    ttl = settings.channel_check_cache_ttl
    if row.subscribed and now - row.checked_at < ttl + grace:
        return Access.ALLOWED
    if not row.subscribed and now - row.checked_at < min(ttl, 30):
        return Access.REQUIRED
    return None


async def check(bot: Bot, uid: int, *, force: bool = False) -> Access:
    if not settings.required_channel_enabled:
        return Access.ALLOWED
    async with _locks.setdefault(uid, asyncio.Lock()):
        now = time()
        row = await _read(uid)
        if not force and (cached := _cached(row, now)):
            return cached

        # Reserve a request across workers. An explicit button press can follow
        # a normal lookup immediately, but repeated presses are throttled.
        values = dict(channel=settings.channel_handle, telegram_id=uid, attempted_at=now)
        stmt = insert(Membership).values(**values).on_conflict_do_update(
            index_elements=["channel", "telegram_id"], set_={"attempted_at": now, "temporary_failure": False},
            where=Membership.attempted_at <= now - RETRY_SECONDS,
        )
        async with crud.async_session() as db, db.begin():
            reserved = (await db.execute(stmt)).rowcount
        if not reserved:
            latest = await _read(uid)
            if force:
                return Access.LIMITED
            grace = GRACE_SECONDS if latest and latest.temporary_failure else 0
            return _cached(latest, time(), grace) or Access.UNAVAILABLE

        try:
            member = await bot.get_chat_member("@" + settings.channel_handle, uid, request_timeout=4)
        except (TelegramNetworkError, TelegramRetryAfter, TelegramServerError, TimeoutError) as exc:
            logger.warning("Channel check temporarily unavailable ({})", type(exc).__name__)
            async with crud.async_session() as db, db.begin():
                await db.execute(_row(uid).where(Membership.attempted_at == now).values(temporary_failure=True))
            latest = await _read(uid)
            return _cached(latest, time(), GRACE_SECONDS) or Access.UNAVAILABLE
        except TelegramAPIError as exc:
            # Never include the request URL or bot token in logs.
            logger.warning("Check the channel name and bot admin rights ({})", type(exc).__name__)
            return Access.UNAVAILABLE

        # A join/leave event received during the request wins over its response.
        subscribed = is_member(member)
        async with crud.async_session() as db, db.begin():
            saved = await db.execute(_row(uid).where(
                Membership.checked_at < now, Membership.attempted_at == now,
            ).values(subscribed=subscribed, checked_at=time(), attempted_at=now if force else 0))
        if not saved.rowcount:
            return _cached(await _read(uid), time()) or Access.UNAVAILABLE
        return Access.ALLOWED if subscribed else Access.REQUIRED


async def record_event(uid: int, subscribed: bool, timestamp: float) -> bool:
    # Ignore unrelated channel subscribers and delayed updates older than a lookup.
    async with crud.async_session() as db, db.begin():
        changed = await db.execute(_row(uid).where(
            Membership.checked_at < timestamp + 1,
        ).values(subscribed=subscribed, checked_at=timestamp, attempted_at=0, temporary_failure=False))
        return bool(changed.rowcount)


async def remember_prompt(uid: int, message_id: int) -> bool:
    async with crud.async_session() as db, db.begin():
        row = (await db.execute(_row(uid).values(prompt_id=message_id).returning(
            Membership.subscribed, Membership.checked_at,
        ))).first()
        return bool(row and row.subscribed and time() - row.checked_at < settings.channel_check_cache_ttl)


async def take_prompt(uid: int):
    """Only one of the automatic update and button press may resume a start."""
    async with crud.async_session() as db, db.begin():
        row = await db.get(Membership, (settings.channel_handle, uid))
        if not row or not row.prompt_id or _cached(row, time()) != Access.ALLOWED:
            return None
        prompt_id = row.prompt_id
        claimed = await db.execute(_row(uid).where(
            Membership.prompt_id == prompt_id, Membership.subscribed.is_(True),
        ).values(prompt_id=None))
        return prompt_id if claimed.rowcount else None
