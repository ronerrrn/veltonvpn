"""Subscription refresh history. Never infer a device from a shared IP or user agent."""

from datetime import datetime
import hashlib

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.sqlite import insert

from bot.database import crud
from bot.database.models import SubscriptionDevice as Device


def device_hash(sub_id: int, hwid: str) -> str | None:
    value = hwid.strip()
    if not value or len(value) > 256 or value.lower() in {"unknown", "null", "undefined"}:
        return None
    return hashlib.sha256(f"{sub_id}:{value}".encode()).hexdigest()


async def is_blocked(sub_id: int, digest: str) -> bool:
    async with crud.async_session() as db:
        return bool(await db.scalar(select(Device.blocked).where(
            Device.subscription_id == sub_id, Device.device_hash == digest,
        )))


async def record_refresh(sub_id: int, digest: str, platform: str, model: str) -> bool:
    """Upsert only on successful delivery. A concurrent block must win."""
    values = dict(
        platform=platform.strip()[:48] or "VPN-клиент",
        model=model.strip()[:64],
        last_seen=datetime.utcnow(),
    )
    statement = insert(Device).values(subscription_id=sub_id, device_hash=digest, **values)
    async with crud.async_session() as db:
        result = await db.execute(statement.on_conflict_do_update(
            index_elements=["subscription_id", "device_hash"],
            set_=values, where=Device.blocked.is_(False),
        ))
        await db.commit()
        return result.rowcount == 1


async def list_devices(sub_id: int) -> list[dict]:
    async with crud.async_session() as db:
        rows = await db.scalars(select(Device).where(
            Device.subscription_id == sub_id,
        ).order_by(Device.blocked, Device.last_seen.desc()))
        return [
            dict(id=row.id, name=row.name, platform=row.platform, model=row.model,
                 lastSeen=row.last_seen.isoformat(timespec="seconds") + "Z", blocked=row.blocked)
            for row in rows
        ]


async def change_device(sub_id: int, device_id: int, changes: dict | None) -> bool:
    statement = delete(Device) if changes is None else update(Device).values(**changes)
    async with crud.async_session() as db:
        result = await db.execute(statement.where(
            Device.subscription_id == sub_id, Device.id == device_id,
        ))
        await db.commit()
        return result.rowcount == 1
