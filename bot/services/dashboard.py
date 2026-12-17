"""Small installation dashboard. Calendar buckets are Moscow time."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from sqlalchemy import select

from bot.database import crud
from bot.database.models import User, Subscription, TrialGrant, Payment, Activation, TrafficOrder

MOSCOW = timedelta(hours=3)


def local(dt):
    return (dt + MOSCOW).strftime("%d.%m.%Y %H:%M") if dt else "—"


async def dashboard():
    today = (datetime.utcnow() + MOSCOW).date()
    days = {today - timedelta(days=i): {"sales": 0, "signups": 0} for i in reversed(range(14))}
    gross = {"today": defaultdict(Decimal), "month": defaultdict(Decimal)}
    async with crud.async_session() as db:
        users = list(await db.scalars(select(User.created_at)))
        active = dict((await db.execute(select(Subscription.telegram_id, Subscription.plan_key)
                                       .where(crud.active_subscription_filter()).order_by(Subscription.id))).all())
        trials = dict((await db.execute(select(TrialGrant.telegram_id, TrialGrant.started_at))).all())
        payments = (await db.execute(
            select(Payment.telegram_id, Payment.updated_at, Payment.currency, Payment.amount,
                   TrafficOrder.traffic_bytes)
            .outerjoin(TrafficOrder, TrafficOrder.payment_id == Payment.id)
            .where(Payment.status == "paid", Payment.amount > 0)
        )).all()
        extensions = set(await db.scalars(
            select(Payment.telegram_id).join(Activation, Activation.payment_id == Payment.id)
            .where(Payment.status == "paid", Payment.amount > 0, Activation.created.is_(False),
                   ~Payment.id.in_(select(TrafficOrder.payment_id)))
        ))
    for created in users:
        day = (created + MOSCOW).date()
        if day in days:
            days[day]["signups"] += 1
    buyers = Counter()
    converted = set()
    packs, traffic_gb = 0, 0
    for uid, paid, currency, amount, traffic in payments:
        buyers[uid] += 1
        if uid in trials and trials[uid] <= paid:
            converted.add(uid)
        day = (paid + MOSCOW).date()
        if day in days:
            days[day]["sales"] += 1
        if day == today:
            gross["today"][currency] += Decimal(str(amount))
        if day.replace(day=1) == today.replace(day=1):
            gross["month"][currency] += Decimal(str(amount))
            if traffic:
                packs += 1
                traffic_gb += traffic // 1024**3
    return dict(users=len(users), active=len(active), paid=sum(uid in buyers for uid in active),
                trial=sum(plan == "trial" for plan in active.values()), trials=len(trials),
                converted=len(converted), renewed=len(extensions), buyers=len(buyers), repeat=sum(n > 1 for n in buyers.values()),
                packs=packs, trafficGb=traffic_gb,
                revenue={k: {c: str(v.quantize(Decimal("0.01"))) for c, v in values.items()}
                         for k, values in gross.items()},
                series=[dict(date=day.strftime("%d.%m"), **values) for day, values in days.items()])
