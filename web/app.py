"""VelTon VPN — FastAPI Web Application."""

from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from bot.config import settings
from bot.database import init_db
from web.routes import api, miniapp, pages, platega, sub_proxy


BASE_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure database tables exist
    await init_db()
    yield


app = FastAPI(
    title="VelTon VPN",
    description="Minimalist Monochrome Website & Admin Panel for VelTon VPN",
    version="1.0.0",
    lifespan=lifespan,
)

# Static files & Templates
static_dir = BASE_DIR / "static"
templates_dir = BASE_DIR / "templates"

app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
templates = Jinja2Templates(directory=str(templates_dir))
app.state.templates = templates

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
