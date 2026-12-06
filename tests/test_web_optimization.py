"""Tests for web optimization features (compression, caching, DB queries, asset loading)."""

from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp import web as aiohttp_web
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from bot.database import crud, models
from bot.services.marzban import MarzbanAPI
from web.app import app


class WebOptimizationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
        self.session_factory = async_sessionmaker(
            self.engine, class_=AsyncSession, expire_on_commit=False
        )
        async with self.engine.begin() as conn:
            await conn.run_sync(models.Base.metadata.create_all)

        self.crud_patch = patch.object(crud, "async_session", self.session_factory)
        self.init_db_patch = patch("web.app.init_db", new=AsyncMock())
        self.crud_patch.start()
        self.init_db_patch.start()

    async def asyncTearDown(self):
        self.init_db_patch.stop()
        self.crud_patch.stop()
        await self.engine.dispose()

    def test_gzip_and_static_cache_headers_and_conditional_scripts(self):
        with TestClient(app) as client:
            home = client.get("/", headers={"Accept-Encoding": "gzip"})
            self.assertEqual(home.status_code, 200)
            self.assertEqual(home.headers.get("content-encoding"), "gzip")
            # Landing page must defer main.js and avoid loading qrcode.min.js
            self.assertNotIn("qrcode.min.js", home.text)
            self.assertIn("main.js?v=6.2", home.text)
            self.assertIn("defer", home.text)

            css_versioned = client.get(
                "/static/css/main.css?v=7.1",
                headers={"Accept-Encoding": "gzip"},
            )
            self.assertEqual(css_versioned.status_code, 200)
            self.assertEqual(css_versioned.headers.get("content-encoding"), "gzip")
            self.assertEqual(
                css_versioned.headers.get("cache-control"),
                "public, max-age=604800",
            )

            favicon = client.get("/static/favicon.png")
            self.assertEqual(favicon.status_code, 200)
            self.assertEqual(
                favicon.headers.get("cache-control"),
                "public, max-age=86400",
            )

    async def test_crud_counts_limit_and_noop_get_or_create_user(self):
        for i in range(5):
            await crud.get_or_create_user(
                telegram_id=1000 + i,
                username=f"user{i}",
                first_name=f"User {i}",
            )

        # Calling again with identical values returns existing user with referral_code preserved
        u0 = await crud.get_or_create_user(
            telegram_id=1000,
            username="user0",
            first_name="User 0",
        )
        self.assertEqual(u0.telegram_id, 1000)
        self.assertTrue(bool(u0.referral_code))

        # Updated profile fields persist cleanly
        u0_updated = await crud.get_or_create_user(
            telegram_id=1000,
            username="user0_new",
            first_name="User Zero",
        )
        self.assertEqual(u0_updated.username, "user0_new")
        self.assertEqual(u0_updated.first_name, "User Zero")

        self.assertEqual(await crud.count_users(), 5)
        limited = await crud.get_all_users(limit=3)
        self.assertEqual(len(limited), 3)
        self.assertEqual([u.telegram_id for u in limited], [1004, 1003, 1002])

        await crud.create_subscription(
            telegram_id=1000,
            marzban_username="VelTonVPN_1000",
            plan_key="1month",
            subscription_url="https://veltonvpn.win/sub/tok1",
            traffic_limit_bytes=500 * 1024**3,
            expires_at=None,
        )
        sub_disabled = await crud.create_subscription(
            telegram_id=1001,
            marzban_username="VelTonVPN_1001",
            plan_key="1month",
            subscription_url="https://veltonvpn.win/sub/tok2",
            traffic_limit_bytes=500 * 1024**3,
            expires_at=None,
        )
        await crud.update_subscription_status(sub_disabled.id, "disabled")
        self.assertEqual(await crud.count_active_subscriptions(), 1)

        p1 = await crud.create_payment(
            telegram_id=1000,
            plan_key="1month",
            method="sbp",
            amount=135.0,
            currency="RUB",
            status="paid",
        )
        await crud.create_payment(
            telegram_id=1001,
            plan_key="1month",
            method="sbp",
            amount=135.0,
            currency="RUB",
            status="pending",
        )
        self.assertIsNotNone(p1.id)
        self.assertEqual(await crud.count_payments(), 2)
        self.assertEqual(await crud.count_payments("paid"), 1)

    async def test_marzban_pooled_session_reuses_and_closes_cleanly(self):
        async def handle_user(request):
            return aiohttp_web.json_response({"username": request.match_info["username"]})

        mock_app = aiohttp_web.Application()
        mock_app.router.add_get("/api/user/{username}", handle_user)

        runner = aiohttp_web.AppRunner(mock_app)
        await runner.setup()
        site = aiohttp_web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]

        client = MarzbanAPI()
        client.base_url = f"http://127.0.0.1:{port}/api"
        client._token = "test-jwt"
        client._token_expires = 9999999999
        client.set_pooled(True)
        try:
            u1 = await client.get_user("alice")
            session_ref = client._session
            self.assertIsNotNone(session_ref)
            u2 = await client.get_user("bob")
            self.assertIs(client._session, session_ref)
            self.assertEqual(u1["username"], "alice")
            self.assertEqual(u2["username"], "bob")
        finally:
            await client.close()
            self.assertIsNone(client._session)
            await runner.cleanup()


if __name__ == "__main__":
    unittest.main()
