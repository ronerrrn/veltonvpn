"""VelTon VPN — REST API routes."""

from datetime import datetime, timedelta, timezone
import secrets
import time
from typing import Dict, List, Optional
from pydantic import BaseModel, Field, field_validator
from fastapi import APIRouter, Depends, HTTPException, Request, status

from bot.config import PLANS, get_total_traffic_bytes, settings
from bot.database import crud
from bot.services.marzban import marzban
from bot.services.subscription_lookup import (
    build_public_sub_url,
    resolve_subscription_for_query,
)
from bot.utils.helpers import format_bytes, generate_vpn_username
from web.auth import require_admin

router = APIRouter(prefix="/api", tags=["api"])


# ── Schemas ──────────────────────────────────────────────────────────

class IssueSubscriptionRequest(BaseModel):
    telegram_id: Optional[int] = None
    plan_key: str = "1month"
    days: Optional[int] = None
    traffic_gb: Optional[int] = 500
    note: Optional[str] = "Web Admin issue"


class ExtendSubscriptionRequest(BaseModel):
    sub_id: int
    days: int = 30


class ToggleSubscriptionRequest(BaseModel):
    sub_id: int
    active: bool


class CreatePromoRequest(BaseModel):
    code: str
    reward_type: str = "days"  # "days" or "plan"
    reward_days: Optional[int] = 30
    reward_plan_key: Optional[str] = "1month"
    reward_traffic_gb: int = 500
    max_uses: int = 10
    description: Optional[str] = ""


class ServerLeaseRequest(BaseModel):
    contact: str = Field(..., min_length=2, max_length=120)
    country: Optional[str] = Field(default=None, max_length=80)
    purpose: Optional[str] = Field(default=None, max_length=120)
    comment: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("contact", "country", "purpose", "comment", mode="before")
    @classmethod
    def _strip_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None


_SERVER_REQ_WINDOW_SEC = 600
_SERVER_REQ_MAX_PER_IP = 5
_server_request_hits: Dict[str, List[float]] = {}


def _extract_client_ip(request: Request) -> str:
    real_ip = (request.headers.get("x-real-ip") or "").strip()
    if real_ip:
        return real_ip
    forwarded = (request.headers.get("x-forwarded-for") or "").strip()
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _check_server_request_rate_limit(client_ip: str) -> None:
    now = time.monotonic()
    cutoff = now - _SERVER_REQ_WINDOW_SEC
    recent = [ts for ts in _server_request_hits.get(client_ip, []) if ts > cutoff]
    if len(recent) >= _SERVER_REQ_MAX_PER_IP:
        _server_request_hits[client_ip] = recent
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Слишком много заявок. Пожалуйста, попробуйте через несколько минут.",
        )
    recent.append(now)
    _server_request_hits[client_ip] = recent
    # Keep bounded memory if many unique IPs hit the endpoint
    if len(_server_request_hits) > 2048:
        stale = [
            ip for ip, stamps in _server_request_hits.items()
            if not stamps or stamps[-1] <= cutoff
        ]
        for ip in stale:
            _server_request_hits.pop(ip, None)


# ── Admin Subscription Operations ────────────────────────────────────

@router.post("/admin/issue-subscription")
async def issue_subscription(
    req: IssueSubscriptionRequest,
    admin_user: str = Depends(require_admin),
):
    """Issue a new subscription directly from the web admin panel."""
    # Determine days and traffic
    days = req.days
    plan_key = req.plan_key

    if days:
        # Custom duration — use explicitly provided traffic limit
        traffic_gb = req.traffic_gb or settings.default_traffic_limit_gb
        traffic_bytes = traffic_gb * 1024**3
    elif plan_key in PLANS:
        # Preset plan — same total traffic calculation as the bot
        days = PLANS[plan_key]["days"]
        traffic_bytes = get_total_traffic_bytes(plan_key)
    else:
        days = 30
        traffic_gb = req.traffic_gb or settings.default_traffic_limit_gb
        traffic_bytes = traffic_gb * 1024**3
    tg_id = req.telegram_id or secrets.randbelow(900000000) + 100000000

    # Ensure user exists in DB
    await crud.get_or_create_user(telegram_id=tg_id, first_name="Web Created")

    marzban_username = generate_vpn_username(tg_id)
    sub_url = f"{settings.subscription_url_prefix}/sub/{marzban_username}"

    # Try creating in Marzban
    try:
        marzban_res = await marzban.create_user(
            username=marzban_username,
            days=days,
            traffic_bytes=traffic_bytes,
            note=req.note or f"Issued by admin {admin_user}",
        )
        raw_sub_url = (marzban_res.get("subscription_url") or "").strip()
        if raw_sub_url.startswith(("http://", "https://")):
            sub_url = raw_sub_url
        elif raw_sub_url:
            sub_url = f"{settings.subscription_url_prefix.rstrip('/')}/{raw_sub_url.lstrip('/')}"
    except Exception as e:
        # If Marzban is offline/unreachable in dev, allow fallback creation in DB
        pass

    expires_at = datetime.utcnow() + timedelta(days=days)
    sub = await crud.create_subscription(
        telegram_id=tg_id,
        marzban_username=marzban_username,
        plan_key=plan_key,
        subscription_url=sub_url,
        traffic_limit_bytes=traffic_bytes,
        expires_at=expires_at,
    )

    return {
        "success": True,
        "subscription_id": sub.id,
        "marzban_username": marzban_username,
        "subscription_url": sub.subscription_url,
        "expires_at": expires_at.isoformat(),
    }


@router.post("/admin/extend-subscription")
async def extend_subscription(
    req: ExtendSubscriptionRequest,
    admin_user: str = Depends(require_admin),
):
    """Extend an existing subscription by specified days."""
    target_sub = await crud.get_subscription_by_id(req.sub_id)
    if not target_sub:
        raise HTTPException(status_code=404, detail="Subscription not found")

    # Update in Marzban
    try:
        await marzban.extend_user(target_sub.marzban_username, extra_days=req.days)
    except Exception:
        pass

    # Update in DB
    now = datetime.utcnow()
    base_date = max(target_sub.expires_at or now, now)
    new_expires = base_date + timedelta(days=req.days)

    await crud.set_subscription_expiry(target_sub.id, new_expires)
    await crud.update_subscription_status(target_sub.id, "active")

    return {
        "success": True,
        "new_expires_at": new_expires.strftime("%d.%m.%Y %H:%M"),
    }


@router.post("/admin/reset-traffic/{sub_id}")
async def reset_traffic(
    sub_id: int,
    admin_user: str = Depends(require_admin),
):
    """Reset user's used traffic to 0 in Marzban."""
    target_sub = await crud.get_subscription_by_id(sub_id)
    if not target_sub:
        raise HTTPException(status_code=404, detail="Subscription not found")

    try:
        await marzban.reset_traffic(target_sub.marzban_username)
        return {"success": True, "message": "Трафик успешно сброшен"}
    except Exception as e:
        return {"success": False, "message": f"Ошибка сброса: {str(e)}"}


@router.post("/admin/toggle-subscription")
async def toggle_subscription(
    req: ToggleSubscriptionRequest,
    admin_user: str = Depends(require_admin),
):
    """Enable or disable a subscription."""
    target_sub = await crud.get_subscription_by_id(req.sub_id)
    if not target_sub:
        raise HTTPException(status_code=404, detail="Subscription not found")

    new_status = "active" if req.active else "disabled"
    try:
        if req.active:
            await marzban.enable_user(target_sub.marzban_username)
        else:
            await marzban.disable_user(target_sub.marzban_username)
    except Exception:
        pass

    await crud.update_subscription_status(target_sub.id, new_status)
    return {"success": True, "status": new_status}


@router.delete("/admin/subscription/{sub_id}")
async def delete_subscription(
    sub_id: int,
    admin_user: str = Depends(require_admin),
):
    """Delete a subscription from Marzban and database."""
    target_sub = await crud.get_subscription_by_id(sub_id)
    if not target_sub:
        raise HTTPException(status_code=404, detail="Subscription not found")

    try:
        await marzban.delete_user(target_sub.marzban_username)
    except Exception:
        pass

    await crud.delete_subscription(sub_id)
    return {"success": True}


# ── Promo Code API ───────────────────────────────────────────────────

@router.post("/admin/promo/create")
async def create_promo(
    req: CreatePromoRequest,
    admin_user: str = Depends(require_admin),
):
    """Create a new promotional code."""
    promo = await crud.create_promo_code(
        code=req.code,
        reward_type=req.reward_type,
        max_uses=req.max_uses,
        description=req.description,
        reward_plan_key=req.reward_plan_key,
        reward_days=req.reward_days,
        reward_traffic_gb=req.reward_traffic_gb,
    )
    return {"success": True, "code": promo.code, "id": promo.id}


@router.delete("/admin/promo/{code}")
async def delete_promo(
    code: str,
    admin_user: str = Depends(require_admin),
):
    """Delete promo code."""
    deleted = await crud.delete_promo_code(code)
    return {"success": deleted}


# ── Public Lookup API ────────────────────────────────────────────────

@router.get("/subscription/lookup")
async def lookup_subscription(
    q: str,
    admin_user: str = Depends(require_admin),
):
    """Lookup subscription details by key or username (admin only)."""
    sub, marzban_user = await resolve_subscription_for_query(
        q,
        allow_marzban_only_by_token=True,
        allow_marzban_only_by_username=True,
    )
    if not sub and not marzban_user:
        return {"found": False}

    username = (
        sub.marzban_username
        if sub
        else str((marzban_user or {}).get("username") or "")
    )
    used_traffic = (marzban_user or {}).get("used_traffic", 0) or 0
    limit_traffic = (
        sub.traffic_limit_bytes
        if (sub and sub.traffic_limit_bytes is not None)
        else (settings.default_traffic_limit_gb * 1024**3)
    )
    if marzban_user and marzban_user.get("data_limit"):
        limit_traffic = marzban_user["data_limit"]
    elif marzban_user and not sub and "data_limit" in marzban_user:
        limit_traffic = 0

    expires_at = sub.expires_at if sub else None
    if marzban_user and marzban_user.get("expire"):
        expires_at = datetime.fromtimestamp(
            marzban_user["expire"], tz=timezone.utc
        ).replace(tzinfo=None)
    elif marzban_user and not sub and marzban_user.get("expire") is None:
        expires_at = None

    sub_status = (marzban_user or {}).get("status") or (sub.status if sub else "active")
    sub_url = build_public_sub_url(sub, marzban_user, username)

    return {
        "found": True,
        "username": username,
        "plan_key": sub.plan_key if sub else "Персональный",
        "status": sub_status,
        "used_traffic_str": format_bytes(used_traffic),
        "limit_traffic_str": format_bytes(limit_traffic) if limit_traffic > 0 else "∞",
        "expires_at": expires_at.strftime("%d.%m.%Y") if expires_at else "—",
        "subscription_url": sub_url,
    }


# ── Server Lease Request API ─────────────────────────────────────────

@router.post("/server-request")
async def submit_server_request(req: ServerLeaseRequest, request: Request):
    """Customer submits request for personal dedicated VPN server lease."""
    if not req.contact or len(req.contact) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Пожалуйста, укажите ваш контакт (Telegram @username или номер)",
        )

    _check_server_request_rate_limit(_extract_client_ip(request))

    saved = await crud.create_server_request(
        contact=req.contact,
        country=req.country,
        purpose=req.purpose,
        comment=req.comment,
    )

    return {
        "success": True,
        "request_id": saved.id,
        "manager_contact": "@sidneyvpn",
        "manager_url": "https://t.me/sidneyvpn",
        "message": "Заявка успешно отправлена! Менеджер свяжется с вами в Telegram.",
    }


@router.get("/admin/server-requests")
async def list_admin_server_requests(
    admin_user: str = Depends(require_admin),
):
    """List all server lease requests for admin panel."""
    requests = await crud.get_all_server_requests()
    return {"requests": [
        {
            "id": r.id,
            "contact": r.contact,
            "country": r.country,
            "purpose": r.purpose,
            "comment": r.comment,
            "status": r.status,
            "created_at": r.created_at.strftime("%d.%m.%Y %H:%M") if r.created_at else "—",
        }
        for r in requests
    ]}

