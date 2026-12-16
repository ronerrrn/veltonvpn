"""Telegram Mini App API."""
from fastapi import APIRouter
from . import mini_admin, mini_devices, mini_payments, mini_profile, mini_promo
from .mini_auth import verify_telegram_init_data as verify_telegram_init_data

__all__ = ["router", "verify_telegram_init_data"]

router = APIRouter(prefix="/api/miniapp", tags=["miniapp"])
for module in (mini_admin, mini_profile, mini_devices, mini_payments, mini_promo):
    router.include_router(module.router)
