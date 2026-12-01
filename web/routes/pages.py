"""VelTon VPN — Page routes (HTML views)."""

from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Form, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse

from bot.config import PLANS, settings
from bot.database import crud
from bot.database.models import Subscription
from bot.services.marzban import marzban
from bot.utils.helpers import format_bytes, format_remaining_time
from web.auth import (
    clear_admin_cookie,
    get_current_admin,
    require_admin,
    set_admin_cookie,
    verify_credentials,
)

router = APIRouter(tags=["pages"])


@router.get("/", response_class=HTMLResponse)
async def home_page(request: Request):
    """Main landing page."""
    templates = request.app.state.templates
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "plans": PLANS,
            "channel_url": settings.channel_url,
            "support_url": settings.support_chat_url,
            "bot_username": "VelTonVPN_bot",
            "is_admin": bool(get_current_admin(request)),
        },
    )
@router.get("/app", response_class=HTMLResponse)
async def miniapp_page(request: Request):
    """Telegram Mini App page."""
    templates = request.app.state.templates
    return templates.TemplateResponse(
        request=request,
        name="miniapp.html",
        context={
            "plans": PLANS,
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

    if q:
        sub = await crud.find_subscription(q.strip())
        if sub:
            # Try fetching live Marzban stats
            marzban_user = None
            try:
                marzban_user = await marzban.get_user(sub.marzban_username)
            except Exception:
                pass

            used_traffic = 0
            limit_traffic = sub.traffic_limit_bytes or (settings.default_traffic_limit_gb * 1024**3)
            expires_at = sub.expires_at

            if marzban_user:
                used_traffic = marzban_user.get("used_traffic", 0) or 0
                if marzban_user.get("data_limit"):
                    limit_traffic = marzban_user["data_limit"]
                if marzban_user.get("expire"):
                    expires_at = datetime.fromtimestamp(marzban_user["expire"])

            traffic_percent = min(100, int((used_traffic / limit_traffic * 100))) if limit_traffic > 0 else 0
            days_left = max(0, (expires_at - datetime.utcnow()).days) if expires_at else 0

            # Sub URL — prefer the real token-based link returned by Marzban
            sub_url = sub.subscription_url or ""
            marzban_sub_url = ((marzban_user or {}).get("subscription_url") or "").strip()
            if marzban_sub_url.startswith(("http://", "https://")):
                sub_url = marzban_sub_url
            elif marzban_sub_url:
                sub_url = f"{settings.subscription_url_prefix.rstrip('/')}/{marzban_sub_url.lstrip('/')}"
            if not sub_url:
                sub_url = f"{settings.subscription_url_prefix.rstrip('/')}/sub/{sub.marzban_username}"

            sub_data = {
                "sub": sub,
                "marzban_user": marzban_user,
                "used_traffic_str": format_bytes(used_traffic),
                "limit_traffic_str": format_bytes(limit_traffic),
                "traffic_percent": traffic_percent,
                "expires_at_str": expires_at.strftime("%d.%m.%Y %H:%M") if expires_at else "Бессрочно",
                "days_left": days_left,
                "sub_url": sub_url,
                "status": sub.status,
            }
        else:
            error_msg = f"Подписка по запросу «{q}» не найдена."

    return templates.TemplateResponse(
        request=request,
        name="subscription.html",
        context={
            "query": q or "",
            "sub_data": sub_data,
            "error_msg": error_msg,
            "channel_url": settings.channel_url,
            "support_url": settings.support_chat_url,
            "is_admin": bool(get_current_admin(request)),
        },
    )


# ═══════════════════════════════════════════════════════════════
#  ADMIN PANEL PAGES (/admin-panel)
# ═══════════════════════════════════════════════════════════════

@router.get("/admin-panel/login", response_class=HTMLResponse)
@router.get("/admin/login", response_class=HTMLResponse)
async def admin_login_page(request: Request):
    """Admin login page."""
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
async def admin_login_submit(
    request: Request,
    response: Response,
    username: str = Form(...),
    password: str = Form(...),
):
    """Handle admin login form submission."""
    if verify_credentials(username, password):
        resp = RedirectResponse(url="/admin-panel", status_code=status.HTTP_302_FOUND)
        set_admin_cookie(resp, username)
        return resp

    templates = request.app.state.templates
    return templates.TemplateResponse(
        request=request,
        name="admin/login.html",
        context={"error": "Неверный логин или пароль"},
        status_code=status.HTTP_401_UNAUTHORIZED,
    )


@router.get("/admin-panel/logout")
@router.get("/admin/logout")
async def admin_logout():
    """Logout admin and redirect to login page."""
    resp = RedirectResponse(url="/admin-panel/login", status_code=status.HTTP_302_FOUND)
    clear_admin_cookie(resp)
    return resp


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
    subscriptions = await crud.get_all_subscriptions(limit=100)
    users = await crud.get_all_users()
    promo_codes = await crud.list_promo_codes()
    payments = await crud.get_all_payments(limit=50)
    server_requests = await crud.get_all_server_requests(limit=50)

    # Check Marzban health & system info
    marzban_online = False
    marzban_stats = {}
    try:
        marzban_online = await marzban.health_check()
        if marzban_online:
            marzban_stats = await marzban.get_system_stats()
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
            "subscriptions": subscriptions,
            "users": users[:100],
            "promo_codes": promo_codes,
            "payments": payments,
            "server_requests": server_requests,
            "marzban_online": marzban_online,
            "marzban_stats": marzban_stats,
            "plans": PLANS,
            "settings": settings,
        },
    )
