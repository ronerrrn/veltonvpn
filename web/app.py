"""VelTon VPN — FastAPI Web Application."""

from contextlib import asynccontextmanager
from pathlib import Path
import re
from time import perf_counter
from urllib.parse import parse_qs

import aiohttp
from aiogram import Bot
from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.types import Scope

from bot.config import settings
from bot.database import init_db
from bot.services.marzban import marzban
from bot.utils.bot_info import stop_username_refresh
from web.routes.mini_profile import close_profile_cache
from web.routes import api, miniapp, pages, platega, sub_proxy


BASE_DIR = Path(__file__).resolve().parent


class CachedStaticFiles(StaticFiles):
    """StaticFiles with sensible browser Cache-Control headers."""

    async def get_response(self, path: str, scope: Scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304) and "cache-control" not in response.headers:
            # Python 3.11 relies on the OS MIME database, which can lack WebP.
            if path.endswith(".webp"):
                response.headers["Content-Type"] = "image/webp"
            qs = parse_qs(scope.get("query_string", b"").decode("latin-1"))
            if re.fullmatch(r"[a-f0-9]{16}", qs.get("v", [""])[0]):
                response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            else:
                max_age = 604800 if "v" in qs or path.endswith((".woff2", ".woff")) else 86400
                response.headers["Cache-Control"] = f"public, max-age={max_age}"
        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure database tables exist and initialize shared HTTP pools
    await init_db()
    app.state.channel_bot = Bot(settings.bot_token) if settings.required_channel_enabled else None
    marzban.set_pooled(True)
    app.state.http_client = aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(limit=64, ttl_dns_cache=300, ssl=marzban.tls),
        timeout=aiohttp.ClientTimeout(total=10),
    )
    try:
        yield
    finally:
        if app.state.channel_bot:
            await app.state.channel_bot.session.close()
        await close_profile_cache()
        await stop_username_refresh()
        http_client = getattr(app.state, "http_client", None)
        if http_client is not None and not http_client.closed:
            await http_client.close()
        await marzban.close()


app = FastAPI(
    title="VelTon VPN",
    description="Minimalist Monochrome Website & Admin Panel for VelTon VPN",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(GZipMiddleware, minimum_size=500, compresslevel=5)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    started = perf_counter()
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    path = request.url.path
    if path in {"/app", "/api/miniapp/me"}:
        response.headers.append("Server-Timing", f"app;dur={(perf_counter() - started) * 1000:.1f}")
    if path.startswith(("/admin", "/api/admin", "/api/miniapp/", "/api/subscription/lookup")):
        response.headers["Cache-Control"] = "no-store"
    return response

# Static files & Templates
static_dir = BASE_DIR / "static"
templates_dir = BASE_DIR / "templates"

app.mount("/static", CachedStaticFiles(directory=str(static_dir)), name="static")
templates = Jinja2Templates(directory=str(templates_dir))
app.state.templates = templates

@app.get("/healthz", include_in_schema=False)
async def health():
    from bot.database import engine
    async with engine.connect() as conn:
        await conn.exec_driver_sql("SELECT id FROM users LIMIT 1")
    return {"ok": True}


# Register Routers
app.include_router(pages.router)
app.include_router(sub_proxy.router)
app.include_router(api.router)
app.include_router(miniapp.router)
app.include_router(platega.router)



@app.exception_handler(404)
async def custom_404_handler(request: Request, exc):
    return templates.TemplateResponse(
        request=request,
        name="404.html",
        status_code=404,
    )
