"""Web-only session checks. Telegram Mini App uses its own authentication."""
import sqlite3

from fastapi import HTTPException, Request, Response

from bot.config import settings
from web import admin_security

COOKIE_NAME = "__Host-velton_admin_session"
_TRUSTED_PROXY_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}
STATE_ERRORS = (OSError, sqlite3.Error, ValueError)


def extract_client_ip(request: Request) -> str:
    """Return client IP, trusting forwarding headers only from local reverse proxies."""
    client_host = request.client.host if request.client else ""
    if client_host in _TRUSTED_PROXY_HOSTS:
        real_ip = (request.headers.get("x-real-ip") or "").strip()
        if real_ip:
            return real_ip
        forwarded = (request.headers.get("x-forwarded-for") or "").strip()
        if forwarded:
            return forwarded.split(",")[0].strip()
    return client_host or "unknown"


def require_https(request: Request):
    # Only Uvicorn processes forwarded proto, from explicitly trusted peers.
    if request.scope["scheme"] != "https":
        raise HTTPException(403, "Требуется HTTPS")


def session_token(request):
    token = request.cookies.get(COOKIE_NAME)
    header = request.headers.get("authorization", "")
    return token or (header[7:].strip() if header.startswith("Bearer ") else "")


def get_current_admin(request: Request) -> str | None:
    token = session_token(request)
    if not token or request.scope["scheme"] != "https":
        return None
    try:
        if admin_security.valid_session(token):
            return settings.web_admin_username.strip()
    except STATE_ERRORS:
        pass
    return None


def require_admin(request: Request) -> str:
    user = get_current_admin(request)
    if not user:
        raise HTTPException(401, "Требуется авторизация администратора")
    return user


def set_admin_cookie(response: Response, token: str):
    response.set_cookie(COOKIE_NAME, token, max_age=admin_security.SESSION_TTL,
                        secure=True, httponly=True, samesite="strict", path="/")
