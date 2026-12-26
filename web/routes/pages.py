"""VelTon VPN — Page routes (HTML views)."""

from datetime import datetime, timezone
import hashlib
from pathlib import Path
from types import SimpleNamespace
from typing import Optional
from fastapi import APIRouter, Form, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse

from bot.config import (
    DEVICE_LIMIT,
    PLANS,
    TRAFFIC_PACKS,
    get_plan_name,
    build_miniapp_plans_payload,
    get_plan_discounts,
    settings,
)
from bot.database import crud
from bot.services.analytics import sales_summary
from bot.database.models import Subscription
from bot.services.marzban import marzban
from bot.services.referral import FIRST_MONTH_BONUS, MIN_BONUS_WITHDRAWAL, RENEWAL_MONTH_BONUS
from bot.services.subscription_lookup import (
    build_public_sub_url,
    resolve_subscription_for_query,
)
from bot.utils.helpers import format_bytes, format_remaining_time
from web import admin_security
from web.auth import (
    COOKIE_NAME, STATE_ERRORS, extract_client_ip, get_current_admin,
    require_https, session_token, set_admin_cookie,
)

router = APIRouter(tags=["pages"])

_TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"
_HOME_CACHE: Optional[tuple[tuple, str, str]] = None


def _plans_cache_fingerprint() -> tuple:
    return tuple(
        (
            key,
            plan.get("name"),
            plan.get("title"),
            plan.get("days"),
            plan.get("traffic_gb"),
            plan.get("stars"),
            str(plan.get("usd")),
            plan.get("rub"),
            plan.get("badge"),
            plan.get("featured"),
            plan.get("start_param"),
        )
        for key, plan in PLANS.items()
    )


def _template_mtime(name: str) -> float:
    try:
        return (_TEMPLATES_DIR / name).stat().st_mtime
    except OSError:
        return 0.0


@router.get("/", response_class=HTMLResponse)
async def home_page(request: Request):
    """Main landing page (with cached HTML render & ETag support)."""
    global _HOME_CACHE

    cache_key = (
        _template_mtime("base.html"),
        _template_mtime("index.html"),
        settings.channel_url,
        settings.support_chat_url,
        _plans_cache_fingerprint(),
        DEVICE_LIMIT, FIRST_MONTH_BONUS, RENEWAL_MONTH_BONUS, MIN_BONUS_WITHDRAWAL,
    )
    if _HOME_CACHE and _HOME_CACHE[0] == cache_key:
        html_body, etag = _HOME_CACHE[1], _HOME_CACHE[2]
    else:
        templates = request.app.state.templates
        template = templates.get_template("index.html")
        plan_discounts = {key: get_plan_discounts(key) for key in PLANS}
        html_body = template.render(
            request=request,
            device_limit=DEVICE_LIMIT,
            plans=PLANS,
            plan_discounts=plan_discounts,
            first_month_bonus=FIRST_MONTH_BONUS,
            renewal_bonus=RENEWAL_MONTH_BONUS,
            withdraw_min=MIN_BONUS_WITHDRAWAL,
            channel_url=settings.channel_url,
            support_url=settings.support_chat_url,
            bot_username="VelTonVPN_bot",
        )
        etag = f'"{hashlib.sha256(html_body.encode("utf-8")).hexdigest()[:16]}"'
        _HOME_CACHE = (cache_key, html_body, etag)

    headers = {
        "ETag": etag,
        "Cache-Control": "public, max-age=60",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    return HTMLResponse(content=html_body, headers=headers)


_STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
# Build once per worker. No disk reads on the /app request path.
_MINI_ASSETS = {
    name: f"/static/{name}?v={hashlib.sha256((_STATIC_DIR / name).read_bytes()).hexdigest()[:16]}"
    for name in (
        "css/miniapp.css", "js/telegram-web-app.min.js", "js/miniapp-tools.js",
        "js/mini-admin.js", "css/mini-admin.css", "js/qrcode.min.js", "miniapp-globe.svg",
    )
}


@router.get("/app", response_class=HTMLResponse)
async def miniapp_page(request: Request):
    """Telegram Mini App page."""
    templates = request.app.state.templates
    default_plan = PLANS.get("1month") or next(iter(PLANS.values()))
    return templates.TemplateResponse(
        request=request,
        name="miniapp.html",
        headers={"Cache-Control": "no-cache"},
        context={
            "assets": _MINI_ASSETS,
            "device_limit": DEVICE_LIMIT,
            "plans": PLANS,
            "plans_payload": build_miniapp_plans_payload(),
            "traffic_packs": [
                dict(key=key, name=f"+{pack['traffic_gb']} ГБ", rub=pack["rub"], stars=pack["stars"],
                     usd=float(pack["usd"]), bonus=pack["bonus"])
                for key, pack in TRAFFIC_PACKS.items()
            ],
            "channel_enabled": settings.required_channel_enabled,
            "join_url": settings.join_url,
            "first_month_bonus": FIRST_MONTH_BONUS,
            "renewal_bonus": RENEWAL_MONTH_BONUS,
            "withdraw_min": MIN_BONUS_WITHDRAWAL,
            "default_plan_rub": int(default_plan["rub"]),
            "support_url": settings.support_chat_url,
            "bot_username": "VelTonVPN_bot",
        },
    )


@router.get("/payment/success", response_class=HTMLResponse)
async def payment_success(request: Request, payment_id: Optional[int] = None):
    """Page shown by the payment provider after a successful payment."""
    templates = request.app.state.templates
    return templates.TemplateResponse(
        request=request,
        name="payment_result.html",
        context={
            "success": True,
            "payment_id": payment_id,
            "support_url": settings.support_chat_url,
            "bot_username": "VelTonVPN_bot",
        },
    )


@router.get("/payment/fail", response_class=HTMLResponse)
async def payment_fail(request: Request, payment_id: Optional[int] = None):
    """Page shown by the payment provider after a failed payment."""
    templates = request.app.state.templates
    return templates.TemplateResponse(
        request=request,
        name="payment_result.html",
        context={
            "success": False,
            "payment_id": payment_id,
            "support_url": settings.support_chat_url,
            "bot_username": "VelTonVPN_bot",
        },
    )


@router.get("/subscription", response_class=HTMLResponse)
async def subscription_page(request: Request, q: Optional[str] = None):
    """Subscription lookup and management page."""
    templates = request.app.state.templates
    sub_data = None
    error_msg = None
    q_clean = (q or "").strip()

    if q_clean:
        sub, marzban_user = await resolve_subscription_for_query(
            q_clean,
            allow_marzban_only_by_token=True,
            allow_marzban_only_by_username=False,
            allow_username_lookup=False,
        )
        if sub or marzban_user:
            username = (
                sub.marzban_username
                if sub
                else str((marzban_user or {}).get("username") or "")
            )
            used_traffic = 0
            limit_traffic = (
                sub.traffic_limit_bytes
                if (sub and sub.traffic_limit_bytes is not None)
                else (settings.default_traffic_limit_gb * 1024**3)
            )
            expires_at = sub.expires_at if sub else None
            sub_status = sub.status if sub else "active"

            if marzban_user:
                used_traffic = marzban_user.get("used_traffic", 0) or 0
                if marzban_user.get("data_limit"):
                    limit_traffic = marzban_user["data_limit"]
                elif not sub and "data_limit" in marzban_user:
                    limit_traffic = 0
                if marzban_user.get("expire"):
                    expires_at = datetime.fromtimestamp(
                        marzban_user["expire"], tz=timezone.utc
                    ).replace(tzinfo=None)
                elif not sub and marzban_user.get("expire") is None:
                    expires_at = None
                if marzban_user.get("status"):
                    sub_status = marzban_user["status"]

            if limit_traffic > 0:
                traffic_percent = min(100, int((used_traffic / limit_traffic * 100)))
                limit_traffic_str = format_bytes(limit_traffic)
            else:
                traffic_percent = 0
                limit_traffic_str = "∞ (Безлимит)"

            days_left = (
                max(0, (expires_at - datetime.utcnow()).days)
                if expires_at
                else None
            )
            sub_url = build_public_sub_url(
                sub,
                marzban_user,
                username,
                fallback_base_url=str(request.base_url),
            )
            sub_obj = sub or SimpleNamespace(
                marzban_username=username,
                plan_key="Персональный",
            )

            sub_data = {
                "sub": sub_obj,
                "marzban_user": marzban_user,
                "used_traffic_str": format_bytes(used_traffic),
                "limit_traffic_str": limit_traffic_str,
                "traffic_percent": traffic_percent,
                "expires_at_str": expires_at.strftime("%d.%m.%Y %H:%M") if expires_at else "Бессрочно",
                "days_left": days_left,
                "sub_url": sub_url,
                "status": sub_status,
            }
        else:
            error_msg = f"Подписка по запросу «{q_clean}» не найдена."

    return templates.TemplateResponse(
        request=request,
        name="subscription.html",
        context={
            "query": q_clean,
            "sub_data": sub_data,
            "error_msg": error_msg,
            "channel_url": settings.channel_url,
            "support_url": settings.support_chat_url,
        },
    )


# ═══════════════════════════════════════════════════════════════
#  ADMIN PANEL PAGES (/admin-panel)
# ═══════════════════════════════════════════════════════════════

@router.get("/admin-panel/login", response_class=HTMLResponse)
@router.get("/admin/login", response_class=HTMLResponse)
def admin_login_page(request: Request):
    require_https(request)
    if get_current_admin(request):
        return RedirectResponse(url="/admin-panel", status_code=status.HTTP_302_FOUND)

    templates = request.app.state.templates
    return templates.TemplateResponse(
        request=request,
        name="admin/login.html",
        context={"error": None},
    )


@router.post("/admin-panel/login", response_class=HTMLResponse)
@router.post("/admin/login", response_class=HTMLResponse)
def admin_login_submit(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    code: str = Form(""),
):
    require_https(request)
    try:
        result, token = admin_security.authenticate(extract_client_ip(request), username, password, code)
    except STATE_ERRORS:
        result, token = 503, None
    if token:
        response = RedirectResponse("/admin-panel", status_code=302)
        set_admin_cookie(response, token)
        return response

    errors = {
        401: "Проверьте логин, пароль и одноразовый код.",
        429: "Слишком много попыток. Попробуйте через 15 минут.",
        503: "Вход временно недоступен. Проверьте настройку 2FA на сервере.",
    }
    return request.app.state.templates.TemplateResponse(
        request=request, name="admin/login.html",
        context={"error": errors[result]}, status_code=result,
    )


@router.post("/admin-panel/logout")
@router.post("/admin/logout")
def admin_logout(request: Request):
    require_https(request)
    token = session_token(request)
    if token:
        try:
            admin_security.revoke(token)
        except STATE_ERRORS:
            raise HTTPException(503, "Не удалось отозвать сессию") from None
    response = RedirectResponse("/admin-panel/login", status_code=303)
    response.delete_cookie(COOKIE_NAME, secure=True, httponly=True, samesite="strict")
    return response


@router.get("/admin-panel", response_class=HTMLResponse)
@router.get("/admin", response_class=HTMLResponse)
async def admin_dashboard(request: Request):
    """Admin dashboard page."""
    admin_user = get_current_admin(request)
    if not admin_user:
        return RedirectResponse(url="/admin-panel/login", status_code=status.HTTP_302_FOUND)

    templates = request.app.state.templates

    # Fetch stats
    total_users = await crud.count_users()
    active_subs = await crud.count_active_subscriptions()
    total_payments = await crud.count_payments()
    completed_payments = await crud.count_payments(status="paid")

    # Fetch data lists
    subscriptions = await crud.get_all_subscriptions(limit=500)
    users = await crud.get_all_users(limit=500)
    promo_codes = await crud.list_promo_codes()
    payments = await crud.get_all_payments(limit=50)
    server_requests = await crud.get_all_server_requests(limit=50)

    # Check Marzban health & system info in a single call
    marzban_online = False
    marzban_stats = {}
    try:
        stats = await marzban.get_system_stats()
        if isinstance(stats, dict):
            marzban_online = True
            marzban_stats = stats
    except Exception:
        pass

    return templates.TemplateResponse(
        request=request,
        name="admin/dashboard.html",
        context={
            "admin_user": admin_user,
            "total_users": total_users,
            "active_subs": active_subs,
            "total_payments": total_payments,
            "completed_payments": completed_payments,
            "sales": await sales_summary(),
            "subscriptions": subscriptions,
            "users": users,
            "promo_codes": promo_codes,
            "payments": payments,
            "get_plan_name": get_plan_name,
            "server_requests": server_requests,
            "marzban_online": marzban_online,
            "marzban_stats": marzban_stats,
            "plans": PLANS,
            "settings": settings,
        },
    )
