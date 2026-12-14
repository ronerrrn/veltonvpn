"""Daily observations from the existing batch sync, without extra panel calls."""

from datetime import datetime, timedelta, timezone
from math import ceil

from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert

from bot.database import crud
from bot.database.models import TrafficSnapshot as Snapshot


async def record_usage(subs, users, today=None):
    today = today or datetime.now(timezone.utc).date()
    rows = []
    for sub in subs:
        used = users.get(sub.marzban_username, {}).get("used_traffic")
        if isinstance(used, int) and used >= 0:
            rows.append(dict(subscription_id=sub.id, day=today.isoformat(), used=used))
    async with crud.async_session() as db, db.begin():
        if rows:
            stmt = insert(Snapshot)
            await db.execute(stmt.on_conflict_do_update(
                index_elements=["subscription_id", "day"], set_={"used": stmt.excluded.used}
            ), rows)
        await db.execute(delete(Snapshot).where(
            Snapshot.day < (today - timedelta(days=8)).isoformat()
        ))


async def usage_history(sub_id, used, limit, today=None):
    today = today or datetime.now(timezone.utc).date()
    async with crud.async_session() as db:
        data = dict((await db.execute(select(Snapshot.day, Snapshot.used).where(
            Snapshot.subscription_id == sub_id
        ))).all())
    days, totals = [], []
    for offset in range(7, 0, -1):
        day = today - timedelta(days=offset)
        prev = data.get((day - timedelta(days=1)).isoformat())
        end = data.get(day.isoformat())
        gb = None
        if prev is not None and end is not None and end >= prev:
            totals.append(end - prev)
            gb = round((end - prev) / 1024**3, 2)
        days.append(dict(day=day.strftime("%d.%m"), gb=gb))
    estimate = None
    if used is not None and limit and len(totals) >= 3 and sum(totals):
        estimate = max(0, ceil((limit - used) * len(totals) / sum(totals)))
    return dict(days=days, remainingDays=estimate)
