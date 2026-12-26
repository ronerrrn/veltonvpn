"""Tests for web optimization features (compression, caching, DB queries, asset loading, security)."""

from pathlib import Path
import re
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
from web.routes import api as api_routes
from web.routes import pages as page_routes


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
        api_routes._server_request_hits.clear()
        page_routes._HOME_CACHE = None

    async def asyncTearDown(self):
        self.init_db_patch.stop()
        self.crud_patch.stop()
        await self.engine.dispose()

    def test_gzip_local_fonts_etag_and_conditional_scripts(self):
        with TestClient(app) as client:
            home = client.get("/", headers={"Accept-Encoding": "gzip"})
            self.assertEqual(home.status_code, 200)
            self.assertEqual(home.headers.get("content-encoding"), "gzip")
            self.assertIn("etag", home.headers)
            self.assertEqual(home.headers.get("cache-control"), "public, max-age=60")

            # Local fonts, no Google Fonts, no qrcode.min.js or admin.js on landing page
            self.assertNotIn("fonts.googleapis.com", home.text)
            self.assertNotIn("qrcode.min.js", home.text)
            self.assertNotIn("admin.js", home.text)
            self.assertIn("/static/fonts/Onest-cyrillic.woff2", home.text)
            self.assertIn("main.js?v=6.7", home.text)
            self.assertIn("home.css?v=7", home.text)
            self.assertIn('src="/static/js/horizon.js?v=5" defer', home.text)
            self.assertNotIn("ambientBgCanvas", home.text)
            self.assertIn("main.css?v=7.4", home.text)
            self.assertIn("defer", home.text)

            # ETag conditional request returns 304
            etag = home.headers["etag"]
            home_304 = client.get("/", headers={"If-None-Match": etag})
            self.assertEqual(home_304.status_code, 304)

            css_versioned = client.get(
                "/static/css/main.css?v=7.4",
                headers={"Accept-Encoding": "gzip"},
            )
            self.assertEqual(css_versioned.status_code, 200)
            self.assertEqual(css_versioned.headers.get("content-encoding"), "gzip")
            self.assertEqual(
                css_versioned.headers.get("cache-control"),
                "public, max-age=604800",
            )
            self.assertIn("/static/fonts/Onest-cyrillic.woff2", css_versioned.text)

            font_resp = client.get("/static/fonts/Onest-cyrillic.woff2")
            self.assertEqual(font_resp.status_code, 200)
            self.assertEqual(
                font_resp.headers.get("cache-control"),
                "public, max-age=604800",
            )

            qr_resp = client.get("/static/js/qrcode.min.js?v=1.2")
            self.assertEqual(qr_resp.status_code, 200)
            self.assertNotIn("api.qrserver.com", qr_resp.text)

            admin_js_resp = client.get("/static/js/admin.js?v=1.0")
            self.assertEqual(admin_js_resp.status_code, 200)

            favicon = client.get("/static/favicon.png")
            self.assertEqual(favicon.status_code, 200)
            self.assertEqual(
                favicon.headers.get("cache-control"),
                "public, max-age=86400",
            )

    def test_home_navigation_and_static_fallback(self):
        with TestClient(app) as client:
            html = client.get("/").text
            for section in ("tariffs", "dedicated", "features", "platforms",
                            "referral", "lookup", "faq"):
                self.assertIn(f'href="/#{section}"', html)
                self.assertIn(f'<section id="{section}"', html)
            self.assertIn('href="#navigation"', html)
            self.assertIn('href="/subscription"', html)
            self.assertIn('action="/subscription" method="get"', html)
            self.assertIn('href="https://t.me/VelTonVPN_bot"', html)
            self.assertIn('href="https://t.me/sidneyvpn"', html)
            for plan in page_routes.PLANS.values():
                self.assertIn(f'?start={plan["start_param"]}"', html)
            for os in ("ios", "android", "windows", "macos"):
                self.assertIn(f'data-os-pane="{os}"', html)
            self.assertIn('href="#tariffs" class="skip-shot"', html)
            self.assertIn('media="(max-aspect-ratio: 4/5)"', html)
            self.assertIn('src="/static/horizon/ribbon.webp" alt="" fetchpriority="high"', html)
            for asset in ("ribbon.webp", "ribbon-tall.webp", "weave.webp", "alloy.webp", "velton.svg"):
                self.assertIn(f'/static/horizon/{asset}', html)
                response = client.get(f"/static/horizon/{asset}")
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.headers["content-type"].startswith("image/"))
                self.assertLess(len(response.content), 256 * 1024, asset)

    def test_installation_guides_include_platform_downloads_without_scripts(self):
        store = "https://apps.apple.com/app/happ-proxy-utility/id6504287215"
        incy = "https://github.com/INCY-DEV/incy-platforms/releases/latest"
        downloads = {
            "ios": [store],
            "android": [
                "https://play.google.com/store/apps/details?id=com.happproxy",
                "https://github.com/Happ-proxy/happ-android/releases/latest/download/Happ.apk",
            ],
            "windows": ["https://github.com/Happ-proxy/happ-desktop/releases/latest", incy],
            "macos": [store, incy],
        }
        with TestClient(app) as client:
            html = client.get("/").text
            self.assertNotIn("mockupPowerBtn", html)
            for os, urls in downloads.items():
                with self.subTest(os=os):
                    self.assertIn(f'aria-controls="guide-{os}"', html)
                    guide = html.split(f'id="guide-{os}"', 1)[1].split('class="onboard-pane"', 1)[0]
                    guide = guide.split("</section>", 1)[0]
                    self.assertEqual(guide.count("<li>"), 4)
                    self.assertIn('href="/subscription"', guide)
                    actions = guide.split('class="actions"', 1)[1]
                    self.assertEqual(re.findall(r'href="([^"]+)"', actions), urls)
                    asset = f"/static/horizon/os-{os}.webp"
                    self.assertIn(f'src="{asset}"', guide)
                    response = client.get(asset)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.headers["content-type"], "image/webp")
                    self.assertLess(len(response.content), 100 * 1024)

    def test_public_site_copy_and_metadata(self):
        forbidden = re.compile(
            r"vpn|впн|(?:обход\w*|обойти)\s+(?:\w+\s+){0,2}(?:блокиров|ограничен)"
            r"|доступ к заблокирован|разблокировк\w* сайт",
            re.IGNORECASE,
        )
        with TestClient(app, base_url="https://testserver") as client:
            for path in ("/", "/subscription", "/payment/success", "/payment/fail",
                         "/admin-panel/login", "/not-found", "/static/css/home.css",
                         "/docs", "/redoc", "/openapi.json"):
                with self.subTest(path=path):
                    response = client.get(path)
                    self.assertEqual(response.status_code, 404 if path == "/not-found" else 200)
                    # Preserve Telegram destinations, but check labels, metadata and CSS content.
                    copy = re.sub(r'\bhref="[^"]*"', '', response.text)
                    self.assertIsNone(forbidden.search(copy))

    def test_sculpture_controls_are_progressively_enhanced(self):
        with TestClient(app) as client:
            html = client.get("/").text
            # A static visitor can skip the artwork. Only WebGL enables the controls.
            self.assertIn('class="player" role="group" aria-label="Управление скульптурой" hidden', html)
            self.assertIn('aria-label="Приостановить анимацию"', html)
            self.assertIn('data-shift="-1" aria-label="Предыдущая форма"', html)
            self.assertIn('data-shift="1" aria-label="Следующая форма"', html)
            self.assertIn('<span class="fallback-name" aria-hidden="true">VELTON</span>', html)
            scene = client.get("/static/js/horizon.js?v=5", headers={"Accept-Encoding": "gzip"})
            self.assertEqual(scene.status_code, 200)
            self.assertEqual(scene.headers.get("content-encoding"), "gzip")
            self.assertEqual(scene.headers.get("cache-control"), "public, max-age=604800")
            self.assertEqual(client.get("/static/css/home.css?v=7").status_code, 200)

    def test_home_has_native_currency_and_faq_controls(self):
        with TestClient(app) as client:
            html = client.get("/").text

        rates = html.split('<fieldset class="rates">', 1)[1].split("</fieldset>", 1)[0]
        self.assertEqual(re.findall(r'<label for="(\w+)">', rates), ["rub", "stars", "usd"])
        self.assertIn('id="rub" checked', rates)
        costs = rates.split('<span class="cost"')[1:]
        self.assertEqual(len(costs), len(page_routes.PLANS))
        for unit in ("rub", "stars", "usd"):
            self.assertIn(f'type="radio" name="currency" value="{unit}" id="{unit}"', rates)
            for cost in costs:
                price = re.search(fr'data-{unit}="([^"]+)"', cost)
                self.assertIsNotNone(price)
                self.assertIn(f'<span class="{unit}">{price[1]}</span>', cost)

        questions = re.findall(r"<details>(.*?)</details>", html, re.DOTALL)
        self.assertEqual(len(questions), 4)
        for question in questions:
            self.assertRegex(question, r"<summary>[^<]+</summary>\s*<div>\s*<p>\S")

    def test_home_motion_is_progressive(self):
        with TestClient(app) as client:
            html = client.get("/").text
            # Content stays available before any intersection callbacks or if scripts fail.
            self.assertNotIn("scroll-reveal", html)
            self.assertNotIn("arrived", html)
            styles = client.get("/static/css/home.css").text
            self.assertNotRegex(styles, r"animation[^;]*\binfinite\b")
            self.assertRegex(styles, r"(?s)prefers-reduced-motion:\s*reduce.*animation:\s*none !important")

    def test_wordmark_stays_in_front_of_the_sculpture(self):
        with TestClient(app) as client:
            scene = client.get("/static/js/horizon.js").text
            # At the WebGL near plane (z = -w), no ribbon can cover the letters.
            self.assertRegex(scene, r"gl_Position\s*=\s*vec4\(screen,\s*-1\.,\s*1\.\)")
            styles = client.get("/static/css/home.css").text
            self.assertRegex(styles, r"\.rolling \.legend\s*\{[^}]*position:\s*fixed")
            self.assertRegex(styles, r"\.shaded \.legend\s*\{[^}]*visibility:\s*hidden")

    def test_home_assets_do_not_leak_to_other_pages(self):
        with TestClient(app, base_url="https://testserver") as client:
            for route in ("/app", "/subscription", "/payment/success", "/payment/fail",
                          "/admin-panel/login", "/not-found"):
                with self.subTest(route=route):
                    response = client.get(route)
                    self.assertEqual(response.status_code, 404 if route == "/not-found" else 200)
                    self.assertNotIn("/static/horizon/", response.text)
                    self.assertNotIn("horizon.js", response.text)
                    self.assertNotIn("home.css", response.text)
                    if route != "/app":
                        self.assertIn('id="mobileNav"', response.text)

    def test_server_request_validation_and_rate_limit(self):
        with TestClient(app) as client:
            # Too short contact rejected by Pydantic validation
            bad_short = client.post("/api/server-request", json={"contact": "a"})
            self.assertEqual(bad_short.status_code, 422)

            # Oversized comment rejected
            bad_long = client.post(
                "/api/server-request",
                json={"contact": "@tester", "comment": "x" * 1001},
            )
            self.assertEqual(bad_long.status_code, 422)

            # Up to 5 requests per IP succeed, 6th returns 429
            headers = {"X-Real-IP": "198.51.100.42"}
            for i in range(5):
                ok = client.post(
                    "/api/server-request",
                    json={"contact": f"@user{i}", "country": "Германия"},
                    headers=headers,
                )
                self.assertEqual(ok.status_code, 200)
                self.assertTrue(ok.json()["success"])

            limited = client.post(
                "/api/server-request",
                json={"contact": "@user6"},
                headers=headers,
            )
            self.assertEqual(limited.status_code, 429)

    async def test_traffic_history_skips_resets_and_gaps(self):
        from datetime import date, timedelta
        from bot.services.traffic import record_usage, usage_history
        sub = await crud.create_subscription(42, "user", "promo", "url", 100, None)
        today = date(2026, 12, 14)
        for offset, gb in [(8, 30), (7, 1), (6, 2), (5, 3), (4, 4), (2, 8)]:
            await record_usage([sub], {"user": {"used_traffic": gb * 1024**3}},
                               today - timedelta(days=offset))
        result = await usage_history(sub.id, 8 * 1024**3, 12 * 1024**3, today)
        self.assertEqual([d["gb"] for d in result["days"]], [None, 1, 1, 1, None, None, None])
        self.assertEqual(result["remainingDays"], 4)

    async def test_admin_extension_calls_service(self):
        from fastapi import HTTPException
        sub = await crud.create_subscription(42, "user", "promo", "url", 100, None)
        req = api_routes.ExtendSubscriptionRequest(sub_id=sub.id, days=30)
        with patch("bot.services.activation.marzban.extend_user") as extend:
            extend.side_effect = TimeoutError
            with self.assertRaises(HTTPException) as error:
                await api_routes.extend_subscription(req, "admin")
            self.assertEqual(error.exception.status_code, 502)
            self.assertIsNone((await crud.get_subscription_by_id(sub.id)).expires_at)
            extend.side_effect = None
            extend.return_value = {"expire": 2100000000, "data_limit": 100}
            result = await api_routes.extend_subscription(req, "admin")
            self.assertTrue(result["success"])
            self.assertIsNotNone((await crud.get_subscription_by_id(sub.id)).expires_at)

    async def test_sales_separate_currencies(self):
        from bot.services.analytics import sales_summary
        paid = await crud.create_payment(1, "1month", "sbp", 100, "RUB", status="paid")
        await crud.create_payment(1, "1month", "stars", 50, "XTR", status="paid")
        await crud.create_payment(2, "1month", "sbp", 200, "RUB")
        await crud.create_payment(3, "1month", "bonus", 0, "RUB", status="paid")
        await crud.add_advertiser_earning(paid.id, 9, 1, 50, "RUB", 50)
        summary = await sales_summary()
        self.assertEqual((summary["buyers"], summary["repeat"]), (1, 1))
        self.assertEqual(summary["currencies"]["RUB"]["net"], 50)
        self.assertEqual(summary["currencies"]["XTR"]["gross"], 50)

    def test_admin_dashboard_loads_admin_js_and_unified_table(self):
        with (
            patch("web.routes.pages.get_current_admin", return_value="admin"),
            patch("web.routes.pages.marzban.get_system_stats", new=AsyncMock(return_value={"version": "test"})),
        ):
            with TestClient(app) as client:
                dash = client.get("/admin-panel")
                self.assertEqual(dash.status_code, 200)
                self.assertIn("admin.js?v=1.0", dash.text)
                self.assertIn("от 399 ₽ / мес", dash.text)
                self.assertNotIn("VelTon VPN", dash.text)
                self.assertNotIn("table-wrap", dash.text)
                self.assertNotIn("admin-table", dash.text)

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
