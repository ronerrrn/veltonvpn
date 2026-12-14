"""Tests for subscription URL/token parsing, lookup, and web routes."""

import base64
from datetime import datetime, timedelta, timezone
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch
import unittest

from aiohttp import web as aiohttp_web
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from bot.database import crud, models
from bot.services.marzban import MarzbanAPI
from bot.utils.helpers import decode_marzban_token, parse_subscription_query
from web.app import app


def make_marzban_token(username: str, ts: int = 1796510954, sig: str = "Pw5CG87QtY") -> str:
    payload = f"{username},{ts}".encode("utf-8")
    b64 = base64.b64encode(payload).decode("ascii").rstrip("=")
    return f"{b64}{sig}"


class SubscriptionParserTests(unittest.TestCase):
    def test_parse_full_url_and_variants(self):
        token = make_marzban_token("VelTonVPN_sample", ts=1796510954, sig="TESTSIG123")
        for raw in (
            f"https://veltonvpn.win/sub/{token}",
            f"  https://veltonvpn.win/sub/{token}/  ",
            f"http://veltonvpn.win/sub/{token}?raw=1",
            f"https://veltonvpn.win/sub/{token}/info",
            f"veltonvpn.win/sub/{token}",
            f"/sub/{token}",
            f"«https://veltonvpn.win/sub/{token}»",
            f"happ://add/https%3A%2F%2Fveltonvpn.win%2Fsub%2F{token}",
        ):
            parsed = parse_subscription_query(raw)
            self.assertIsNotNone(parsed, msg=raw)
            assert parsed is not None
            self.assertEqual(parsed.token_or_user, token, msg=raw)
            self.assertEqual(parsed.path_prefix, "/sub", msg=raw)
            self.assertTrue(parsed.is_url, msg=raw)

    def test_parse_empty_and_prefix_only_rejected(self):
        for raw in (
            "",
            "   ",
            "https://veltonvpn.win",
            "https://veltonvpn.win/",
            "https://veltonvpn.win/sub/",
            "/sub/",
        ):
            self.assertIsNone(parse_subscription_query(raw), msg=raw)

    def test_parse_bare_token_and_username(self):
        token = make_marzban_token("VelTonVPN_sample", ts=1796510954, sig="TESTSIG123")
        p_tok = parse_subscription_query(token)
        self.assertIsNotNone(p_tok)
        assert p_tok is not None
        self.assertEqual(p_tok.token_or_user, token)
        self.assertFalse(p_tok.is_url)

        p_user = parse_subscription_query("VelTonVPN_sample")
        self.assertIsNotNone(p_user)
        assert p_user is not None
        self.assertEqual(p_user.token_or_user, "VelTonVPN_sample")
        self.assertFalse(p_user.is_url)

    def test_decode_marzban_token_real_and_padded(self):
        # Synthetic 45-char Marzban hashed token (unpadded base64(username,ts) + 10-char sig)
        sample_token = make_marzban_token("VelTonVPN_sample", ts=1796510954, sig="TESTSIG123")
        self.assertEqual(
            decode_marzban_token(sample_token),
            "VelTonVPN_sample",
        )
        # All base64 padding lengths
        for uname in ("a", "ab", "abc", "VelTonVPN_123456789", "user_name-1"):
            tok = make_marzban_token(uname, ts=1796510954)
            self.assertEqual(decode_marzban_token(tok), uname)

        # Legacy JWT
        header = base64.urlsafe_b64encode(b'{"alg":"HS256"}').decode().rstrip("=")
        body = base64.urlsafe_b64encode(
            json.dumps({"sub": "VelTonVPN_sample", "access": "subscription"}).encode()
        ).decode().rstrip("=")
        self.assertEqual(decode_marzban_token(f"{header}.{body}.sig"), "VelTonVPN_sample")

        # Invalid inputs
        self.assertIsNone(decode_marzban_token("VelTonVPN_sample"))
        self.assertIsNone(decode_marzban_token("short"))
        self.assertIsNone(decode_marzban_token("has space token 123456"))


class SubscriptionDBAndWebTests(unittest.IsolatedAsyncioTestCase):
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

    async def test_crud_find_subscription_strict_segment_and_case(self):
        old_token = make_marzban_token("VelTonVPN_sample", ts=1700000000, sig="OLD1234567")
        await crud.create_subscription(
            telegram_id=111222,
            marzban_username="VelTonVPN_sample",
            plan_key="12months",
            subscription_url=f"https://198.51.100.10:8443/sub/{old_token}",
            traffic_limit_bytes=500 * 1024**3,
            expires_at=datetime.utcnow() + timedelta(days=30),
        )
        await crud.create_subscription(
            telegram_id=333444,
            marzban_username="VelTonVPN_alice",
            plan_key="1month",
            subscription_url="https://veltonvpn.win/sub/TOK_1",
            traffic_limit_bytes=500 * 1024**3,
            expires_at=datetime.utcnow() + timedelta(days=30),
        )
        await crud.create_subscription(
            telegram_id=555666,
            marzban_username="VelTonVPN_bob",
            plan_key="1month",
            subscription_url="https://veltonvpn.win/sub/TOKA1",
            traffic_limit_bytes=500 * 1024**3,
            expires_at=datetime.utcnow() + timedelta(days=30),
        )

        # Exact and case-insensitive username
        self.assertEqual((await crud.find_subscription("VelTonVPN_sample")).telegram_id, 111222)
        self.assertEqual((await crud.find_subscription("veltonvpn_sample")).telegram_id, 111222)

        # Different host/scheme still matches stored token
        found = await crud.find_subscription(f"https://veltonvpn.win/sub/{old_token}")
        self.assertIsNotNone(found)
        self.assertEqual(found.marzban_username, "VelTonVPN_sample")

        # Legacy /sub/<username> URL
        found_legacy = await crud.find_subscription("https://veltonvpn.win/sub/VelTonVPN_sample")
        self.assertIsNotNone(found_legacy)
        self.assertEqual(found_legacy.telegram_id, 111222)

        # LIKE wildcard escaping: TOK_1 must NOT match TOKA1, and TOK_1 matches alice
        self.assertEqual((await crud.find_subscription("TOK_1")).marzban_username, "VelTonVPN_alice")
        self.assertIsNone(await crud.find_subscription("https://veltonvpn.win/sub/TOK_X"))

        # Partial prefix queries must NOT leak random records
        for bad in ("VelTonVPN", "sub", "https://veltonvpn.win", "https://veltonvpn.win/sub/"):
            self.assertIsNone(await crud.find_subscription(bad), msg=bad)

    async def test_web_subscription_rotated_token_and_marzban_only(self):
        new_token = make_marzban_token("VelTonVPN_sample", ts=1796510954, sig="TESTSIG123")
        old_token = make_marzban_token("VelTonVPN_sample", ts=1700000000, sig="OLD1234567")

        await crud.create_subscription(
            telegram_id=111222,
            marzban_username="VelTonVPN_sample",
            plan_key="12months",
            subscription_url=f"https://198.51.100.10:8443/sub/{old_token}",
            traffic_limit_bytes=6000 * 1024**3,
            expires_at=datetime.utcnow() + timedelta(days=365),
        )

        expire_ts = int((datetime.now(timezone.utc) + timedelta(days=958)).timestamp())
        sample_marzban = {
            "username": "VelTonVPN_sample",
            "status": "active",
            "used_traffic": int(4.34 * 1024**3),
            "data_limit": int(15.72 * 1024**4),
            "expire": expire_ts,
            "subscription_url": f"https://veltonvpn.win/sub/{new_token}",
        }
        only_token = make_marzban_token("VelTonVPN_onlypanel", ts=1796510954, sig="VALID12345")
        only_marzban = {
            "username": "VelTonVPN_onlypanel",
            "status": "active",
            "used_traffic": 1024**3,
            "data_limit": 500 * 1024**3,
            "expire": expire_ts,
            "subscription_url": f"https://veltonvpn.win/sub/{only_token}",
        }

        async def fake_get_user(username: str):
            return {
                "VelTonVPN_sample": sample_marzban,
                "VelTonVPN_onlypanel": only_marzban,
            }.get(username)

        async def fake_resolve_by_token(token: str, path_prefix: str = "/sub"):
            if token == new_token:
                return {"username": "VelTonVPN_sample", "user": sample_marzban, "verified": True}
            if token == only_token:
                return {"username": "VelTonVPN_onlypanel", "user": only_marzban, "verified": True}
            decoded = decode_marzban_token(token)
            if decoded:
                return {"username": decoded, "user": await fake_get_user(decoded), "verified": False}
            return None

        with (
            patch("bot.services.subscription_lookup.marzban.get_user", side_effect=fake_get_user),
            patch("bot.services.subscription_lookup.marzban.resolve_by_token", side_effect=fake_resolve_by_token),
        ):
            client = TestClient(app)

            # 1. Exact screenshot query: DB subscription searched via fresh rotated Marzban URL
            resp = client.get(
                "/subscription",
                params={"q": f"https://veltonvpn.win/sub/{new_token}"},
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn("VelTonVPN_sample", resp.text)
            self.assertIn("Активна", resp.text)
            self.assertIn(f"https://veltonvpn.win/sub/{new_token}", resp.text)
            self.assertNotIn("не найдена", resp.text)

            # 2. Marzban-only user (not in DB) searched via valid subscription link
            resp_only = client.get(
                "/subscription",
                params={"q": f"https://veltonvpn.win/sub/{only_token}"},
            )
            self.assertEqual(resp_only.status_code, 200)
            self.assertIn("VelTonVPN_onlypanel", resp_only.text)
            self.assertIn("Персональный", resp_only.text)
            self.assertNotIn("не найдена", resp_only.text)

            # 3. Bare Marzban-only username is NOT exposed on public /subscription
            resp_bare_only = client.get("/subscription", params={"q": "VelTonVPN_onlypanel"})
            self.assertEqual(resp_bare_only.status_code, 200)
            self.assertIn("не найдена", resp_bare_only.text)

            # 4. Forged token for existing DB user MUST be rejected
            forged = make_marzban_token("VelTonVPN_sample", ts=1796510954, sig="FAKE000000")
            resp_forged = client.get("/subscription", params={"q": f"https://veltonvpn.win/sub/{forged}"})
            self.assertEqual(resp_forged.status_code, 200)
            self.assertIn("не найдена", resp_forged.text)

            # 5. /sub/{token} proxy respects DB-only rule and blocks forged tokens
            self.assertEqual(client.get(f"/sub/{forged}").status_code, 404)
            self.assertEqual(client.get(f"/sub/{only_token}").status_code, 404)
            resp_sub_ok = client.get(f"/sub/{new_token}")
            self.assertEqual(resp_sub_ok.status_code, 200)
            self.assertIn("4.3 GB", resp_sub_ok.text)
            self.assertIn("15.7 TB", resp_sub_ok.text)

            # 6. Admin lookup finds Marzban-only user by username too
            from web.auth import require_admin
            app.dependency_overrides[require_admin] = lambda: "admin"
            try:
                api_res = client.get("/api/subscription/lookup", params={"q": "VelTonVPN_onlypanel"})
                self.assertEqual(api_res.status_code, 200)
                self.assertTrue(api_res.json()["found"])
                self.assertEqual(api_res.json()["username"], "VelTonVPN_onlypanel")
            finally:
                app.dependency_overrides.clear()

    async def test_expired_limited_disabled_stub_for_happ(self):
        from urllib.parse import unquote

        token = make_marzban_token("VelTonVPN_expired", ts=1700000000)
        async with self.session_factory() as session:
            session.add(
                models.Subscription(
                    telegram_id=5555,
                    marzban_username="VelTonVPN_expired",
                    plan_key="1month",
                    subscription_url=f"https://veltonvpn.win/sub/{token}",
                    traffic_limit_bytes=500 * 1024**3,
                    status="expired",
                    expires_at=datetime.utcnow() - timedelta(days=2),
                )
            )
            await session.commit()

        scenarios = [
            ("expired", "⛔ Подписка истекла", "Подписка истекла"),
            ("limited", "⛔ Трафик исчерпан", "Трафик исчерпан"),
            ("disabled", "⛔ Подписка отключена", "Подписка отключена"),
        ]

        client = TestClient(app)
        for status_val, expected_entry, expected_announce in scenarios:
            marzban_info = {
                "username": "VelTonVPN_expired",
                "status": status_val,
                "used_traffic": 500 * 1024**3,
                "data_limit": 500 * 1024**3,
                "expire": int((datetime.now(timezone.utc) - timedelta(days=2)).timestamp()),
                "subscription_url": f"/sub/{token}",
            }
            with (
                patch("bot.services.subscription_lookup.marzban.get_user", new=AsyncMock(return_value=marzban_info)),
                patch("bot.services.subscription_lookup.marzban.resolve_by_token", new=AsyncMock(return_value=None)),
            ):
                resp = client.get(f"/sub/{token}", headers={"User-Agent": "Happ/2.0.0"})
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.headers.get("profile-update-interval"), "1")
                self.assertIn("expire=", resp.headers.get("subscription-userinfo", ""))

                announce_hdr = resp.headers.get("announce", "")
                self.assertTrue(announce_hdr.startswith("base64:"))
                announce_txt = base64.b64decode(announce_hdr.split(":", 1)[1]).decode("utf-8")
                self.assertIn(expected_announce, announce_txt)

                decoded_body = base64.b64decode(resp.content).decode("utf-8")
                decoded_unquoted = unquote(decoded_body)
                self.assertIn("vless://00000000-0000-0000-0000-000000000000@127.0.0.1:443", decoded_body)
                self.assertIn(expected_entry, decoded_unquoted)
                self.assertIn("Продлить", decoded_unquoted)

                # Browser still gets the HTML status page
                browser_resp = client.get(f"/sub/{token}", headers={"User-Agent": "Mozilla/5.0"})
                self.assertEqual(browser_resp.status_code, 200)
                self.assertIn("text/html", browser_resp.headers.get("content-type", ""))

    async def test_marzban_client_http_token_verification(self):
        valid_token = make_marzban_token("VelTonVPN_sample", ts=1796510954, sig="TESTSIG123")
        forged_token = make_marzban_token("VelTonVPN_sample", ts=1796510954, sig="FAKE000000")

        async def handle_info(request):
            if request.match_info["token"] == valid_token:
                return aiohttp_web.json_response({
                    "username": "VelTonVPN_sample",
                    "status": "active",
                    "used_traffic": 1000,
                    "data_limit": 5000,
                    "expire": 1900000000,
                    "subscription_url": f"https://veltonvpn.win/sub/{valid_token}",
                })
            return aiohttp_web.Response(status=404, text="Not found")

        async def handle_user(request):
            if request.match_info["username"] == "VelTonVPN_sample":
                return aiohttp_web.json_response({
                    "username": "VelTonVPN_sample",
                    "status": "active",
                    "used_traffic": 1000,
                    "data_limit": 5000,
                    "expire": 1900000000,
                    "subscription_url": "/sub/DIFFERENT_TOKEN",
                })
            return aiohttp_web.Response(status=404, text="Not found")

        async def handle_sub(request):
            if request.match_info["token"] == valid_token:
                return aiohttp_web.Response(status=200, text="vless://...")
            return aiohttp_web.Response(status=404, text="Invalid token")

        mock_app = aiohttp_web.Application()
        mock_app.router.add_get("/sub/{token}/info", handle_info)
        mock_app.router.add_get("/sub/{token}", handle_sub)
        mock_app.router.add_get("/api/user/{username}", handle_user)

        runner = aiohttp_web.AppRunner(mock_app)
        await runner.setup()
        site = aiohttp_web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]

        try:
            client = MarzbanAPI()
            client.base_url = f"http://127.0.0.1:{port}/api"
            client._token = "test-jwt"
            client._token_expires = 9999999999

            # Valid token verified via /info
            res_ok = await client.resolve_by_token(valid_token)
            self.assertIsNotNone(res_ok)
            self.assertTrue(res_ok["verified"])
            self.assertEqual(res_ok["username"], "VelTonVPN_sample")

            # Forged token rejected via /info + /sub
            res_bad = await client.resolve_by_token(forged_token)
            self.assertIsNotNone(res_bad)
            self.assertFalse(res_bad["verified"])
        finally:
            await runner.cleanup()


if __name__ == "__main__":
    unittest.main()
