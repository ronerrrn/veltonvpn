"""Registered devices."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from bot.database import crud
from bot.services import devices

from .mini_auth import verify_telegram_init_data

router = APIRouter()


class DeviceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str | None = Field(default=None, min_length=1, max_length=40)
    blocked: bool | None = None


async def device_subscription(tg_user: dict = Depends(verify_telegram_init_data)):
    sub = await crud.get_active_subscription(int(tg_user["id"]))
    if not sub or (sub.expires_at and sub.expires_at <= datetime.utcnow()):
        raise HTTPException(404, "Активная подписка не найдена")
    return sub.id


@router.get("/devices")
async def get_devices(sub_id: int = Depends(device_subscription)):
    return await devices.list_devices(sub_id)


@router.patch("/devices/{device_id}")
async def edit_device(device_id: int, req: DeviceUpdate, sub_id: int = Depends(device_subscription)):
    changes = req.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(400, "Нет изменений")
    if not await devices.change_device(sub_id, device_id, changes):
        raise HTTPException(404, "Устройство не найдено")
    return await devices.list_devices(sub_id)


@router.delete("/devices/{device_id}")
async def forget_device(device_id: int, sub_id: int = Depends(device_subscription)):
    if not await devices.change_device(sub_id, device_id, None):
        raise HTTPException(404, "Устройство не найдено")
    return await devices.list_devices(sub_id)
