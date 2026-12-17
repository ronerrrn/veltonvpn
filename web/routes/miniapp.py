"""Telegram Mini App API."""
from fastapi import APIRouter, Depends, HTTPException, Request

from bot.config import settings
from bot.services.channel import Access, check

from . import mini_admin, mini_devices, mini_payments, mini_profile, mini_promo
from .mini_auth import verify_telegram_init_data as verify_telegram_init_data

__all__ = ["router", "verify_telegram_init_data"]


async def require_channel(request: Request, user=Depends(verify_telegram_init_data)):
    if not settings.required_channel_enabled:
        return
    endpoint = request.scope["endpoint"]
    # Existing invoices must still be settled. Ownership is checked by each handler.
    if endpoint in (mini_payments.check_miniapp_crypto_payment, mini_payments.check_miniapp_platega_payment):
        return
    force = endpoint is mini_profile.get_miniapp_profile and request.query_params.get("check_channel") == "1"
    result = await check(request.app.state.channel_bot, int(user["id"]), force=force)
    if result != Access.ALLOWED:
        code = {Access.REQUIRED: 403, Access.UNAVAILABLE: 503, Access.LIMITED: 429}[result]
        raise HTTPException(code, detail={"channel": result.name, "message": result.value},
                            headers={"Cache-Control": "no-store"})


router = APIRouter(prefix="/api/miniapp", tags=["miniapp"], dependencies=[Depends(require_channel)])
for module in (mini_admin, mini_profile, mini_devices, mini_payments, mini_promo):
    router.include_router(module.router)
