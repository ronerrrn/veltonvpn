"""Mini App actions against a temporary DB and stubbed subscription provider."""

import asyncio
from datetime import datetime, timedelta
import hashlib
import re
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
from bot.utils import bot_info
from web.app import app
from web.routes import mini_profile as miniapp


class MiniAppToolsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.addAsyncCleanup(miniapp.close_profile_cache)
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

    async def test_local_deferred_sdk_and_hashed_assets(self):
        page = await self.client.get("/app")
        self.assertIn("app;dur=", page.headers["server-timing"])
        self.assertIn('class="profile-skeleton"', page.text)
        self.assertNotRegex(page.text, r'<(?:script|link|img)[^>]+(?:src|href)="https?://')
        scripts = re.findall(r'<script defer[^>]*src="([^"]+)"', page.text)
        self.assertEqual(len(scripts), 2)
        self.assertIn("telegram-web-app.min.js", scripts[0])
        self.assertIn("miniapp-tools.js", scripts[1])
        self.assertNotRegex(page.text, r'<(?:script|link)[^>]+(?:mini-admin|qrcode)')
        for url in scripts:
            asset = await self.client.get(url)
            self.assertEqual(asset.status_code, 200)
            self.assertIn("immutable", asset.headers["cache-control"])
            self.assertEqual(url.split("?v=")[1], hashlib.sha256(asset.content).hexdigest()[:16])

    async def test_panel_cache_deduplicates_and_refreshes_in_background(self):
        sub = await self.subscription()
        start = asyncio.Event()
        finish = asyncio.Event()

        async def panel(username):
            start.set()
            await finish.wait()
            return self.remote

        with patch.object(marzban, "get_user", side_effect=panel) as get:
            calls = asyncio.gather(miniapp._panel_user(sub), miniapp._panel_user(sub))
            await asyncio.wait_for(start.wait(), 1)
            finish.set()
            await calls
            self.assertEqual((await miniapp._panel_user(sub))[1], "hit")
            get.assert_awaited_once()
            finish.clear()
            start.clear()
            self.remote["used_traffic"] = 900
            with patch.object(miniapp, "_FRESH_SECONDS", 0):
                old, source = await asyncio.wait_for(miniapp._panel_user(sub), 1)
                self.assertEqual((source, old["used_traffic"]), ("stale", 200))
                await asyncio.wait_for(start.wait(), 1)
                finish.set()
                await asyncio.gather(*miniapp._panel_requests.values())
            self.assertEqual((await miniapp._panel_user(sub))[0]["used_traffic"], 900)
            sub.expires_at = datetime.utcnow() + timedelta(days=31)
            self.assertEqual((await miniapp._panel_user(sub))[1], "miss")
            sub.subscription_url = "/sub/new-token"
            self.assertEqual((await miniapp._panel_user(sub))[1], "miss")
            sub.telegram_id += 1
            self.assertEqual((await miniapp._panel_user(sub))[1], "miss")

    async def test_panel_timeout_uses_local_subscription_then_recovers(self):
        await self.subscription()
        with patch.object(miniapp, "_PANEL_TIMEOUT", 0.02), patch.object(
            marzban, "get_user", side_effect=self._slow_panel
        ):
            response = await asyncio.wait_for(self.client.get("/api/miniapp/me"), 2)
        self.assertIn('desc="fallback"', response.headers["server-timing"])
        self.assertEqual(response.headers["cache-control"], "no-store")
        sub = response.json()["subscription"]
        self.assertTrue(sub["isActive"])
        self.assertFalse(sub["usageAvailable"])
        self.assertEqual(sub["subUrl"], "https://site.test/sub/token-123")
        self.assertTrue((await self.client.get("/api/miniapp/me")).json()["subscription"]["usageAvailable"])

    async def _slow_panel(self, username):
        await asyncio.sleep(10)

    async def test_paid_history_is_limited_after_filtering(self):
        async with crud.async_session() as db:
            for i in range(25):
                db.add(models.Payment(
                    telegram_id=self.user_id, plan_key="1month", method="sbp", amount=i,
                    currency="RUB", status="paid" if i < 22 else "pending",
                    created_at=datetime(2026, 1, 1) + timedelta(days=i),
                ))
            await db.commit()
        response = await self.client.get("/api/miniapp/me")
        self.assertIn('desc="skip"', response.headers["server-timing"])
        payments = response.json()["payments"]
        self.assertEqual(len(payments), 20)
        self.assertEqual([payments[0]["amount"], payments[-1]["amount"]], ["21 ₽", "2 ₽"])
        self.assertEqual(len(await crud.get_payments(self.user_id)), 25)
        marzban.get_user.assert_not_awaited()

    async def test_bot_name_does_not_wait_for_get_me_and_coalesces(self):
        real_bot_username = bot_info.get_bot_username
        slow = AsyncMock(side_effect=self._slow_bot)
        with (
            patch.object(settings, "bot_token", "123:test"),
            patch.object(settings, "bot_username", "configured_bot"),
            patch.object(bot_info, "_cached_username", None),
            patch.object(bot_info, "_retry_after", 0),
            patch.object(bot_info, "_refresh", None),
            patch.object(bot_info, "get_bot_username", slow),
        ):
            try:
                # The profile calls the imported function. Only its background
                # lookup resolves via bot_info.get_bot_username at runtime.
                for _ in range(2):
                    name = await asyncio.wait_for(real_bot_username(background=True), 1)
                    self.assertEqual(name, "configured_bot")
                slow.assert_awaited_once()
            finally:
                await bot_info.stop_username_refresh()

    async def _slow_bot(self):
        await asyncio.sleep(10)

    async def test_advertiser_balances_and_referrals(self):
        self.enterContext(patch.object(settings, "advertiser_payouts_enabled", True))
        async with crud.async_session() as db:
            db.add(models.User(telegram_id=123, is_advertiser=True, bonus_balance=50))
            for i in (1, 2):
                db.add(models.User(telegram_id=i, referred_by=123, referral_bonus_awarded=i == 1))
                db.add(models.AdvertiserEarning(
                    payment_id=i, advertiser_telegram_id=123, invited_telegram_id=i,
                    amount=100, currency="RUB",
                ))
            for status in ("paid", "pending", "rejected"):
                db.add(models.AdvertiserPayout(
                    advertiser_telegram_id=123, currency="RUB", amount=10, status=status
                ))
            await db.commit()
        user = (await self.client.get("/api/miniapp/me")).json()["user"]
        self.assertEqual((user["referralsCount"], user["referralsRewarded"]), (2, 1))
        self.assertEqual(user["bonusBalance"], 50)
        self.assertEqual(user["advertiserPayers"], 2)
        self.assertEqual(user["advertiserEarnings"], {"RUB": 200})
        self.assertEqual(user["advertiserAvailable"], {"RUB": 180})
        self.assertEqual(len(user["advertiserPayouts"]), 3)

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
