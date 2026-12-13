"""VelTon VPN — Web Admin Authentication."""

import base64
import hashlib
import hmac
import json
import time
from typing import Optional

from fastapi import HTTPException, Request, Response, status
from bot.config import settings


COOKIE_NAME = "velton_admin_session"
SESSION_DURATION_SECONDS = 7 * 86400  # 7 days
LOGIN_WINDOW_SECONDS = 900  # 15 minutes
LOGIN_MAX_ATTEMPTS = 5
_TRUSTED_PROXY_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient", ""}
_login_failures: dict[str, list[float]] = {}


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


def is_https_request(request: Request) -> bool:
    """Return True when the original client connection used HTTPS."""
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if proto:
        return proto == "https"
    return request.url.scheme == "https"


def _prune_login_failures(now: float) -> None:
    cutoff = now - LOGIN_WINDOW_SECONDS
    for ip in list(_login_failures):
        recent = [ts for ts in _login_failures[ip] if ts > cutoff]
        if recent:
            _login_failures[ip] = recent
        else:
            _login_failures.pop(ip, None)


def is_login_rate_limited(client_ip: str) -> bool:
    """Check whether ``client_ip`` exceeded allowed failed login attempts."""
    now = time.monotonic()
    cutoff = now - LOGIN_WINDOW_SECONDS
    recent = [ts for ts in _login_failures.get(client_ip, []) if ts > cutoff]
    if recent:
        _login_failures[client_ip] = recent
    else:
        _login_failures.pop(client_ip, None)
    return len(recent) >= LOGIN_MAX_ATTEMPTS


def record_failed_login(client_ip: str) -> None:
    """Record a failed admin login attempt for ``client_ip``."""
    now = time.monotonic()
    cutoff = now - LOGIN_WINDOW_SECONDS
    recent = [ts for ts in _login_failures.get(client_ip, []) if ts > cutoff]
    recent.append(now)
    _login_failures[client_ip] = recent
    if len(_login_failures) > 2048:
        _prune_login_failures(now)


def clear_login_failures(client_ip: str) -> None:
    """Clear failed login tracking after a successful authentication."""
    _login_failures.pop(client_ip, None)


def create_session_token(username: str) -> str:
    """Generate a signed HMAC session token."""
    secret_key = settings.web_secret_key.strip()
    if not secret_key:
        raise ValueError("WEB_SECRET_KEY is not configured")

    payload = {
        "username": username,
        "exp": int(time.time()) + SESSION_DURATION_SECONDS,
    }
    payload_raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_raw).decode("utf-8").rstrip("=")

    signature = hmac.new(
        secret_key.encode("utf-8"),
        payload_b64.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    return f"{payload_b64}.{signature}"


def verify_session_token(token: str) -> Optional[dict]:
    """Verify session token and signature. Return payload dict if valid."""
    secret_key = settings.web_secret_key.strip()
    if not secret_key or not token or "." not in token:
        return None

    try:
        payload_b64, signature = token.split(".", 1)
        expected_sig = hmac.new(
            secret_key.encode("utf-8"),
            payload_b64.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(signature, expected_sig):
            return None

        # Add padding back
        padding = "=" * ((4 - len(payload_b64) % 4) % 4)
        payload_raw = base64.urlsafe_b64decode(payload_b64 + padding).decode("utf-8")
        payload = json.loads(payload_raw)

        if payload.get("exp", 0) < time.time():
            return None

        expected_user = settings.web_admin_username.strip()
        token_user = str(payload.get("username") or "")
        if not expected_user or not hmac.compare_digest(token_user, expected_user):
            return None

        return payload
    except Exception:
        return None


def verify_credentials(username: str, password: str) -> bool:
    """Verify admin login credentials."""
    expected_user = settings.web_admin_username.strip()
    expected_pass = settings.web_admin_password.strip()
    if not expected_user or not expected_pass or not settings.web_secret_key.strip():
        return False

    user_match = hmac.compare_digest(username.strip(), expected_user)
    pass_match = hmac.compare_digest(password.strip(), expected_pass)
    return user_match and pass_match


def get_current_admin(request: Request) -> Optional[str]:
    """Extract authenticated admin username from request cookie, or None."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        # Also check Authorization header for API requests
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()

    if not token:
        return None

    payload = verify_session_token(token)
    if not payload:
        return None

    return payload.get("username")


def require_admin(request: Request) -> str:
    """Dependency that raises 401 if request is not authenticated as admin."""
    admin_user = get_current_admin(request)
    if not admin_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Требуется авторизация администратора",
        )
    return admin_user


def set_admin_cookie(
    response: Response,
    username: str,
    *,
    secure: bool = False,
) -> None:
    """Set secure session cookie on response."""
    token = create_session_token(username)
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_DURATION_SECONDS,
        httponly=True,
        samesite="lax",
        secure=secure,
    )


def clear_admin_cookie(response: Response) -> None:
    """Remove session cookie."""
    response.delete_cookie(key=COOKIE_NAME)
