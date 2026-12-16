"""Promo redemption."""
import time

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field
from bot.services.promos import PromoError, redeem_promo

from .mini_auth import verify_telegram_init_data

router = APIRouter()


class PromoRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str = Field(min_length=1, max_length=50)

_promo_attempts: dict[int, list[float]] = {}


@router.post("/promo")
async def apply_promo(req: PromoRequest, tg_user: dict = Depends(verify_telegram_init_data)):
    telegram_id = int(tg_user["id"])
    now = time.monotonic()
    attempts = [t for t in _promo_attempts.get(telegram_id, []) if now - t < 60]
    if len(attempts) >= 8:
        raise HTTPException(429, "Слишком много попыток. Попробуйте через минуту.")
    if len(_promo_attempts) >= 2048:
        for key in list(_promo_attempts):
            if now - _promo_attempts[key][-1] >= 60:
                del _promo_attempts[key]
    _promo_attempts[telegram_id] = [*attempts, now]
    try:
        result = await redeem_promo(req.code, telegram_id, tg_user.get("username"))
    except PromoError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        logger.exception("Mini App promo activation failed for {}", telegram_id)
        raise HTTPException(502, "Не удалось активировать промокод. Обратитесь в поддержку.") from exc
    return {"days": result.days, "expiresAt": result.expires_at.strftime("%d.%m.%Y")}
