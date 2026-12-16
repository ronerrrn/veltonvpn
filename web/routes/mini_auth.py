"""Signed Telegram sessions."""

import hashlib
import hmac
import json
import time
from typing import Any, Dict
from urllib.parse import parse_qsl

from fastapi import Header, HTTPException, status

from bot.config import settings

INIT_DATA_MAX_AGE_SECONDS = 86400  # 24 hours
INIT_DATA_MAX_FUTURE_SKEW_SECONDS = 300


def verify_telegram_init_data(
    x_telegram_init_data: str = Header(default="", alias="X-Telegram-Init-Data"),
) -> Dict[str, Any]:
    """Проверка подписи и свежести Telegram WebApp initData через BOT_TOKEN."""
    if not x_telegram_init_data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Откройте приложение внутри Telegram",
        )

    if not settings.bot_token:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="BOT_TOKEN не задан в .env",
        )

    parsed = dict(parse_qsl(x_telegram_init_data, keep_blank_values=True))
    received_hash = parsed.pop("hash", None)
    if not received_hash:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Отсутствует подпись Telegram",
        )

    data_check_string = "\n".join(
        f"{k}={v}" for k, v in sorted(parsed.items())
    )
    secret_key = hmac.new(
        b"WebAppData",
        settings.bot_token.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    calculated_hash = hmac.new(
        secret_key,
        data_check_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(calculated_hash, received_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверная подпись Telegram",
        )

    try:
        auth_date = int(parsed.get("auth_date") or 0)
    except (TypeError, ValueError):
        auth_date = 0

    now = time.time()
    if (
        auth_date <= 0
        or auth_date > now + INIT_DATA_MAX_FUTURE_SKEW_SECONDS
        or (now - auth_date) > INIT_DATA_MAX_AGE_SECONDS
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Сессия Telegram устарела, откройте приложение заново",
        )

    user_raw = parsed.get("user")
    if not user_raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Данные пользователя не найдены",
        )

    try:
        return json.loads(user_raw)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ошибка чтения данных пользователя",
        )
