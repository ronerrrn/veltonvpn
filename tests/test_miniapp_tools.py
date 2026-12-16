"""Mini App actions against a temporary DB and stubbed subscription provider."""

from datetime import datetime, timedelta
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bot.config import settings
from bot.database import crud, models
from bot.services import devices
from bot.services.marzban import marzban
from bot.services.promos import PromoError, redeem_promo
from web.app import app
from web.routes import mini_profile as miniapp


class MiniAppToolsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.run_sync(models.Base.metadata.create_all)
        self.enterContext(patch.object(crud, "async_session", async_sessionmaker(engine, expire_on_commit=False)))
        self.enterContext(patch("web.routes.mini_promo._promo_attempts", {}))
        self.enterContext(patch.object(miniapp, "get_bot_username", AsyncMock(return_value="test_bot")))
        self.enterContext(patch.object(settings, "site_domain", "https://site.test"))
        self.enterContext(patch.object(settings, "use_site_subscription", True))
        self.user_id = 123
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://site.test",
        ))
        self.enterContext(patch.dict(app.dependency_overrides, {
            miniapp.verify_telegram_init_data: lambda: {"id": self.user_id, "username": "test"},
        }))
        self.remote = dict(
            expire=int(time.time()) + 86400 * 10, data_limit=50 * 1024**3, status="active",
            subscription_url="https://panel.test/sub/token-123", used_traffic=200,
        )
        self.enterContext(patch.object(marzban, "get_user", AsyncMock(return_value=self.remote)))

    async def subscription(self):
        return await crud.create_subscription(
            self.user_id, "primary", "1month", self.remote["subscription_url"], 1000, None,
        )

    async def test_auth_is_required(self):
        app.dependency_overrides.clear()
        for method, url, body in [
            ("POST", "promo", {"code": "trial"}), ("GET", "devices", None),
            ("PATCH", "devices/1", {"blocked": True}), ("DELETE", "devices/1", None),
        ]:
            response = await self.client.request(method, "/api/miniapp/" + url, json=body)
            self.assertEqual(response.status_code, 401)

    async def test_personal_promo_creates_subscription_once_across_clients(self):
        await crud.create_promo_code("TRIAL", "days", reward_days=3, bound_telegram_id=123)
        with patch.object(marzban, "create_user", AsyncMock(return_value=self.remote)) as create:
            self.user_id = 124
            url = "/api/miniapp/promo"
            self.assertEqual((await self.client.post(url, json={"code": "trial"})).status_code, 400)
            self.user_id = 123
            response = await self.client.post(url, json={"code": "  trial "})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["days"], 3)
            with self.assertRaises(PromoError):
                await redeem_promo("trial", self.user_id)
            create.assert_awaited_once()
            self.assertEqual(create.await_args.kwargs["traffic_bytes"], 50 * 1024**3)

        profile = (await self.client.get("/api/miniapp/me")).json()
        self.assertEqual(profile["subscription"]["subUrl"], "https://site.test/sub/token-123")
        self.assertEqual(profile["subscription"]["planName"], "Промокод")
        self.assertEqual(profile["payments"][0]["method"], "Промокод")

    async def test_promo_grant_failure_releases_claim_and_history_error_does_not(self):
        await self.subscription()
        await crud.create_promo_code("MONTH", "plan", reward_plan_key="1month")
        with patch.object(marzban, "extend_user", AsyncMock(side_effect=TimeoutError)):
            with self.assertRaises(TimeoutError):
                await redeem_promo("MONTH", self.user_id)
        self.assertEqual((await crud.get_promo_code("MONTH")).used_count, 0)
        with (
            patch.object(marzban, "extend_user", AsyncMock(return_value=self.remote)) as extend,
            patch.object(crud, "create_payment", AsyncMock(side_effect=RuntimeError)),
            patch("bot.services.promos.logger"),
        ):
            result = await self.client.post("/api/miniapp/promo", json={"code": "MONTH"})
            self.assertEqual(result.json()["days"], 30)
            self.assertFalse((await self.client.post("/api/miniapp/promo", json={"code": "MONTH"})).is_success)
            extend.assert_awaited_once()

    async def test_days_promo_extends_current_plan_and_can_only_be_used_once(self):
        sub = await self.subscription()
        await crud.create_promo_code("GIFT", "days", reward_days=6, reward_traffic_gb=100, max_uses=10)
        with patch.object(marzban, "extend_user", AsyncMock(return_value=self.remote)) as extend:
            await redeem_promo("gift", self.user_id)
            response = await self.client.post("/api/miniapp/promo", json={"code": "GIFT"})
            self.assertEqual(response.status_code, 400)
            extend.assert_awaited_once_with(
                username=sub.marzban_username, extra_days=6, extra_traffic_bytes=20 * 1024**3,
            )
        self.assertEqual((await crud.get_active_subscription(self.user_id)).plan_key, "1month")
        self.assertEqual((await crud.get_promo_code("GIFT")).used_count, 1)

    async def test_promo_restrictions_and_throttle(self):
        await crud.create_promo_code("OLD", "days", reward_days=1, expires_at=datetime.utcnow() - timedelta(days=1))
        for code in ["OLD"] + ["unknown"] * 7:
            response = await self.client.post("/api/miniapp/promo", json={"code": code})
            self.assertEqual(response.status_code, 400)
        self.assertEqual((await self.client.post("/api/miniapp/promo", json={"code": "test"})).status_code, 429)
        self.assertEqual((await crud.get_promo_code("OLD")).used_count, 0)

    async def test_refresh_rename_block_restore_and_forget(self):
        sub = await self.subscription()
        headers = {"User-Agent": "Happ/2.0", "X-HWID": "hardware123",
                   "X-Device-OS": "Android", "X-Device-Model": "Phone"}
        url = "/api/miniapp/devices"
        upstream = MagicMock()
        response = upstream.get.return_value.__aenter__.return_value
        response.read = AsyncMock(return_value=b"test-config")
        response.status, response.headers = 200, {}
        upstream.closed = False
        with patch.object(app.state, "http_client", upstream, create=True):
            async def refresh():
                return await self.client.get("/sub/token-123", headers=headers)

            self.assertEqual((await refresh()).status_code, 200)
            listing = await self.client.get(url)
            self.assertEqual(listing.headers["cache-control"], "no-store")
            data = listing.json()
            self.assertEqual(len(data), 1)
            self.assertEqual(data[0]["model"], "Phone")
            self.assertNotIn("hardware123", str(data))
            async with crud.async_session() as db:
                row = await db.scalar(select(models.SubscriptionDevice))
                self.assertNotEqual(row.device_hash, headers["X-HWID"])
            path = f"{url}/{data[0]['id']}"
            await self.client.patch(path, json={"name": " Телефон "})
            await refresh()
            rows = (await self.client.get(url)).json()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["name"], "Телефон")
            self.user_id = 777
            await crud.create_subscription(777, "other", "1month", "/sub/token-777", 100, None)
            self.assertEqual((await self.client.get(url)).json(), [])
            self.assertEqual((await self.client.patch(path, json={"blocked": True})).status_code, 404)
            self.assertEqual((await self.client.delete(path)).status_code, 404)
            self.user_id = 123
            self.assertEqual((await self.client.patch(path, json={"name": "  "})).status_code, 422)
            self.assertEqual((await self.client.patch(path, json={"blocked": True})).status_code, 200)
            self.assertEqual((await refresh()).status_code, 403)
            self.assertFalse(await devices.record_refresh(sub.id, row.device_hash, "Android", "Phone"))
            self.assertEqual(upstream.get.call_count, 2)
            await self.client.patch(path, json={"blocked": False})
            self.assertEqual((await refresh()).status_code, 200)
            self.assertEqual((await self.client.delete(path)).json(), [])
            response.status = 502
            self.assertEqual((await refresh()).status_code, 502)
            response.status = 200
            del headers["X-HWID"]
            self.assertEqual((await refresh()).status_code, 200)
            self.assertEqual((await self.client.get(url)).json(), [])

    async def test_browser_and_inactive_clients_do_not_register(self):
        sub = await self.subscription()
        url = "/sub/token-123"
        headers = {"User-Agent": "Mozilla/5.0", "X-HWID": "abc"}
        self.assertEqual((await self.client.get(url, headers=headers)).status_code, 200)
        self.remote["status"] = "disabled"
        headers["User-Agent"] = "Happ"
        await self.client.get(url, headers=headers)
        self.assertEqual(await devices.list_devices(sub.id), [])
        profile = (await self.client.get("/api/miniapp/me")).json()
        self.assertEqual(profile["subscription"]["subUrl"], "")
        self.assertFalse(profile["subscription"]["isActive"])
        self.assertEqual(miniapp._miniapp_url(sub, {"subscription_url": "/sub/primary"}), "")
