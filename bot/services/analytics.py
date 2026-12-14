"""Sales totals for the small SQLite installation. Never mix currencies."""

from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from bot.database import crud
from bot.database.models import AdvertiserEarning, Payment


async def sales_summary(now=None):
    cutoff = (now or datetime.utcnow()) - timedelta(days=30)
    query = (
        select(Payment.telegram_id, Payment.currency, Payment.amount,
               Payment.created_at, AdvertiserEarning.amount)
        .outerjoin(AdvertiserEarning, AdvertiserEarning.payment_id == Payment.id)
        .where(Payment.status == "paid", Payment.amount > 0)
    )
    buyers, repeat = set(), set()
    totals = {}
    async with crud.async_session() as db:
        for user, currency, amount, created, commission in await db.execute(query):
            if user in buyers:
                repeat.add(user)
            buyers.add(user)
            if created < cutoff:
                continue
            row = totals.setdefault(currency, dict(gross=Decimal(0), fees=Decimal(0), count=0))
            row["gross"] += Decimal(str(amount))
            row["fees"] += Decimal(str(commission or 0))
            row["count"] += 1
    for row in totals.values():
        row["net"] = row["gross"] - row["fees"]
        row["average"] = row["gross"] / row["count"]
    return dict(buyers=len(buyers), repeat=len(repeat), currencies=totals)
