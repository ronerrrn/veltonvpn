"""Admin actions in the signed Telegram Mini App."""
import asyncio
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Literal
from uuid import UUID

from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from bot.config import settings
from bot.database import crud
from bot.database.models import AdminEvent, Feedback, Health, Subscription, User
from bot.services.activation import create_grant, extend_subscription
from bot.services.dashboard import dashboard, local
from .mini_auth import verify_telegram_init_data


def admin_id(user=Depends(verify_telegram_init_data)):
    uid = user.get("id") if isinstance(user, dict) else None
    if type(uid) is not int or uid not in settings.admin_ids:
        raise HTTPException(403, "Только для администраторов")
    return uid


router = APIRouter(prefix="/admin", dependencies=[Depends(admin_id)])
Group = Literal["all", "active", "trial", "inactive"]


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: UUID


class Grant(Action):
    user_id: int = Field(gt=0)
    kind: Literal["days", "traffic", "bonus"]
    amount: int = Field(gt=0, le=10000)


class Promo(Action):
    code: str = Field(pattern=r"^[a-zA-Z0-9_-]{3,32}$")
    days: int = Field(gt=0, le=365)
    uses: int = Field(gt=0, le=1000)
    traffic: int = Field(gt=0, le=5000)


class Broadcast(Action):
    group: Group
    message: str = Field(min_length=1, max_length=3500)
    audience: str = Field(min_length=64, max_length=64)


async def begin(uid, req, action, details):
    try:
        async with crud.async_session() as db, db.begin():
            event = AdminEvent(request_id=str(req.request_id), admin_id=uid, action=action, details=details)
            db.add(event)
            await db.flush()
            return event.id
    except IntegrityError as exc:
        raise HTTPException(409, "Запрос уже зарегистрирован. Проверьте журнал.") from exc


async def finish(event, result):
    async with crud.async_session() as db, db.begin():
        await db.execute(update(AdminEvent).where(AdminEvent.id == event).values(result=result))
    return {"message": result}


@router.get("/overview")
async def overview():
    async with crud.async_session() as db:
        checks = list(await db.scalars(select(Health).order_by(Health.name)))
    return {**await dashboard(), "checks": [
        dict(name=c.name, ok=c.ok, detail=c.detail, time=local(c.checked_at))
        if datetime.utcnow() - c.checked_at < timedelta(minutes=75 if c.name == "SQLite" else 12)
        else dict(name=c.name, ok=False, detail="Данные устарели. Проверьте бота.", time=local(c.checked_at))
        for c in checks
    ]}


@router.get("/history/{kind}")
async def history(kind: Literal["feedback", "log"], before: int = 0):
    model = Feedback if kind == "feedback" else AdminEvent
    query = select(model).order_by(model.id.desc()).limit(30)
    if before:
        query = query.where(model.id < before)
    async with crud.async_session() as db:
        rows = list(await db.scalars(query))
    return [dict(id=r.id, time=local(r.created_at), user=r.telegram_id, title=r.category, text=r.message)
            if kind == "feedback" else
            dict(id=r.id, time=local(r.created_at), user=r.admin_id or "Веб", title=r.action,
                 text=f"{r.details} · {r.result}") for r in rows]


@router.get("/user")
async def lookup(q: str = Query(min_length=1, max_length=64)):
    q = q.strip().lstrip("@").lower()
    if not q or (q.isdecimal() and int(q) >= 2**63):
        raise HTTPException(400, "Проверьте ID или username")
    condition = User.telegram_id == int(q) if q.isdecimal() else func.lower(User.username) == q
    async with crud.async_session() as db:
        users = list(await db.scalars(select(User).where(condition).limit(2)))
    if len(users) != 1:
        raise HTTPException(404, "Клиент не найден" if not users else "Уточните Telegram ID")
    user = users[0]
    sub = await crud.get_active_subscription(user.telegram_id)
    payments = (await crud.get_payments(user.telegram_id))[:5]
    return dict(id=user.telegram_id, name=user.first_name, username=user.username, balance=user.bonus_balance,
                blocked=user.is_blocked, plan=sub.plan_key if sub else None,
                expires=local(sub.expires_at) if sub else None,
                gb=round((sub.traffic_limit_bytes or 0) / 1024**3, 2) if sub else 0,
                payments=[f"{local(p.created_at)} · {p.amount:g} {p.currency} · {p.status}" for p in payments])


@router.post("/grant")
async def grant(req: Grant, uid=Depends(admin_id)):
    user = await crud.get_user(req.user_id)
    if not user or user.is_blocked:
        raise HTTPException(400, "Клиент недоступен")
    sub = await crud.get_active_subscription(req.user_id)
    if req.kind == "traffic" and not sub:
        raise HTTPException(400, "Нет активной подписки")
    if req.kind == "days" and req.amount > 365:
        raise HTTPException(400, "Не больше 365 дней")
    label = {"days": "Дни", "bonus": "Бонусы", "traffic": "ГБ"}[req.kind]
    event = await begin(uid, req, "Начисление", f"{req.user_id} · {label} +{req.amount}")
    try:
        if req.kind == "bonus":
            await crud.add_bonus_balance(req.user_id, req.amount)
        elif sub:
            await extend_subscription(sub, req.amount if req.kind == "days" else 0,
                                      req.amount * 1024**3 if req.kind == "traffic" else 0)
        else:
            await create_grant(req.user_id, "promo", req.amount, 500 * req.amount * 1024**3 // 30,
                               user.username, f"Admin grant {event}")
    except Exception as exc:
        logger.exception("Admin grant {} failed", event)
        await finish(event, "Ошибка, требуется сверка")
        raise HTTPException(502, "Проверьте начисление в панели перед повтором") from exc
    return await finish(event, "Начислено")


@router.post("/promo")
async def promo(req: Promo, uid=Depends(admin_id)):
    event = await begin(uid, req, "Промокод", f"{req.code.upper()} · {req.days} дн. · {req.traffic} ГБ/мес. × {req.uses}")
    try:
        await crud.create_promo_code(req.code, "days", max_uses=req.uses, reward_days=req.days,
                                     reward_traffic_gb=req.traffic, created_by=uid)
    except IntegrityError as exc:
        await finish(event, "Код занят")
        raise HTTPException(409, "Код уже существует") from exc
    return await finish(event, f"Создан код {req.code.upper()}")


async def recipients(group):
    q = select(User.telegram_id).where(User.is_blocked.is_(False)).order_by(User.telegram_id)
    active = select(Subscription.telegram_id).where(crud.active_subscription_filter())
    if group == "trial":
        active = active.where(Subscription.plan_key == "trial")
    if group != "all":
        q = q.where(User.telegram_id.not_in(active) if group == "inactive" else User.telegram_id.in_(active))
    async with crud.async_session() as db:
        return list(await db.scalars(q))


def digest(group, ids):
    return sha256(f"{group}:{ids}".encode()).hexdigest()


@router.get("/audience")
async def audience(group: Group):
    ids = await recipients(group)
    return dict(count=len(ids), audience=digest(group, ids))


async def deliver(ids, text, event):
    sent = 0
    try:
        async with Bot(settings.bot_token) as bot:
            for target in ids:
                try:
                    try:
                        await bot.send_message(target, text, parse_mode=None)
                    except TelegramRetryAfter as exc:
                        await asyncio.sleep(exc.retry_after)
                        await bot.send_message(target, text, parse_mode=None)
                    sent += 1
                except Exception:
                    logger.warning("Broadcast {} delivery failed", event)
                await asyncio.sleep(0.08)
    finally:
        await finish(event, f"Доставлено {sent} из {len(ids)}")


@router.post("/broadcast")
async def broadcast(req: Broadcast, tasks: BackgroundTasks, uid=Depends(admin_id)):
    ids = await recipients(req.group)
    if not ids or digest(req.group, ids) != req.audience:
        raise HTTPException(409, "Список получателей пуст или изменился. Обновите предпросмотр.")
    event = await begin(uid, req, "Рассылка", f"{req.group} · {len(ids)} чел. · {req.message[:120]}")
    tasks.add_task(deliver, ids, req.message, event)
    return {"message": "Рассылка началась. Результат появится в журнале."}
