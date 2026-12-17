"""Tests for paired status messages, payment anti-replay, lookup isolation, and admin hardening."""

import asyncio
from datetime import datetime, timedelta
import secrets
import hashlib
import hmac
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode
import unittest

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from bot.config import Settings, settings
from bot.database import crud, models
from bot.services.payment import invoice_matches_payment
from bot.utils.status_messages import (
    STATUS_PAIRS,
    consume_startup_message,
    pick_shutdown_message,
)
from web import auth as web_auth, admin_security
from web.app import app


def make_init_data(bot_token: str, user_id: int, auth_date: int | None = None, username: str = "tester") -> str:
    if auth_date is None:
        auth_date = int(time.time())
    fields = {
        "auth_date": str(auth_date),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps({"id": user_id, "first_name": "Test", "username": username}, separators=(",", ":")),
    }
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    return urlencode(fields)


class StatusMessagesTests(unittest.TestCase):
    def test_all_pairs_match_between_shutdown_and_startup(self):
        self.assertGreaterEqual(len(STATUS_PAIRS), 4)
        pair_map = dict(STATUS_PAIRS)
        self.assertEqual(len(pair_map), len(STATUS_PAIRS))
        for stop_text, start_text in STATUS_PAIRS:
            self.assertTrue(stop_text.strip())
            self.assertTrue(start_text.strip())
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "logs" / ".bot_status_pair.json"

            seen_stops = set()
            prev_stop = None
            for _ in range(30):
                stop_msg = pick_shutdown_message(state_path)
                self.assertIn(stop_msg, pair_map)
                if prev_stop is not None:
                    self.assertNotEqual(stop_msg, prev_stop)
                prev_stop = stop_msg
                seen_stops.add(stop_msg)

                start_msg = consume_startup_message(state_path)
                self.assertEqual(start_msg, pair_map[stop_msg])

            # Cold start without pending shutdown still returns a valid start message
            cold_start = consume_startup_message(state_path)
            self.assertIn(cold_start, pair_map.values())
            self.assertGreater(len(seen_stops), 3)


class SecurityFixesTests(unittest.IsolatedAsyncioTestCase):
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

        self._orig_bot_token = settings.bot_token
        self._orig_admin_user = settings.web_admin_username
        self._orig_admin_pass = settings.web_admin_password
        self._orig_secret = settings.web_secret_key
        settings.bot_token = "123456:TEST_BOT_TOKEN_FOR_UNIT_TESTS"
        settings.web_admin_username = "admin"
        settings.web_admin_password = "StrongTestPassword123!"
        settings.web_secret_key = secrets.token_hex(32)

    async def asyncTearDown(self):
        settings.bot_token = self._orig_bot_token
        settings.web_admin_username = self._orig_admin_user
        settings.web_admin_password = self._orig_admin_pass
        settings.web_secret_key = self._orig_secret
        self.init_db_patch.stop()
        self.crud_patch.stop()
        await self.engine.dispose()

    async def test_miniapp_init_data_rejects_expired_and_accepts_fresh(self):
        user_id = 777001
        fresh = make_init_data(settings.bot_token, user_id, auth_date=int(time.time()))
        expired = make_init_data(settings.bot_token, user_id, auth_date=int(time.time()) - 90000)

        with TestClient(app) as client:
            resp_expired = client.get("/api/miniapp/me", headers={"X-Telegram-Init-Data": expired})
            self.assertEqual(resp_expired.status_code, 401)

            resp_fresh = client.get("/api/miniapp/me", headers={"X-Telegram-Init-Data": fresh})
            self.assertEqual(resp_fresh.status_code, 200)
            self.assertEqual(resp_fresh.json()["user"]["id"], user_id)

    async def test_check_crypto_blocks_invoice_swap_replay_and_double_activation(self):
        tg_id = 777002
        init_data = make_init_data(settings.bot_token, tg_id)

        old_paid = await crud.create_payment(
            telegram_id=tg_id,
            plan_key="1month",
            method="cryptobot",
            amount=1.69,
            currency="USDT",
            external_id="INV_OLD_1M",
            status="paid",
        )
        new_12m = await crud.create_payment(
            telegram_id=tg_id,
            plan_key="12months",
            method="cryptobot",
            amount=13.49,
            currency="USDT",
            external_id="INV_NEW_12M",
            status="pending",
        )
        sbp_payment = await crud.create_payment(
            telegram_id=tg_id,
            plan_key="1month",
            method="platega_sbp",
            amount=135.0,
            currency="RUB",
            external_id="TX_SBP_1",
            status="pending",
        )

        activate_mock = AsyncMock(return_value=None)
        with (
            patch("web.routes.mini_payments.activate_subscription", activate_mock),
            patch(
                "web.routes.mini_payments.cryptobot.check_invoice",
                new=AsyncMock(
                    return_value={
                        "invoice_id": "INV_OLD_1M",
                        "status": "paid",
                        "asset": "USDT",
                        "amount": "1.69",
                        "payload": f"{old_paid.id}:{tg_id}:1month",
                    }
                ),
            ),
        ):
            with TestClient(app) as client:
                # 1. Attacker attempts to replay old 1-month invoice against new 12-month payment
                replay_resp = client.post(
                    "/api/miniapp/check-crypto",
                    headers={"X-Telegram-Init-Data": init_data},
                    json={
                        "payment_id": new_12m.id,
                        "invoice_id": "INV_OLD_1M",
                        "plan_key": "12months",
                    },
                )
                self.assertEqual(replay_resp.status_code, 400)
                self.assertEqual(activate_mock.call_count, 0)

                # 2. Attacker attempts to check an SBP payment via /check-crypto
                wrong_method = client.post(
                    "/api/miniapp/check-crypto",
                    headers={"X-Telegram-Init-Data": init_data},
                    json={"payment_id": sbp_payment.id, "invoice_id": "INV_OLD_1M"},
                )
                self.assertEqual(wrong_method.status_code, 400)
                self.assertEqual(activate_mock.call_count, 0)

        # 3. Legitimate invoice matching payment activates once and rejects mismatches
        with (
            patch("web.routes.mini_payments.activate_subscription", activate_mock),
            patch(
                "web.routes.mini_payments.cryptobot.check_invoice",
                new=AsyncMock(
                    return_value={
                        "invoice_id": "INV_NEW_12M",
                        "status": "paid",
                        "asset": "USDT",
                        "amount": "13.49",
                        "payload": f"{new_12m.id}:{tg_id}:12months",
                    }
                ),
            ),
        ):
            with TestClient(app) as client:
                ok_resp = client.post(
                    "/api/miniapp/check-crypto",
                    headers={"X-Telegram-Init-Data": init_data},
                    json={
                        "payment_id": new_12m.id,
                        "invoice_id": "INV_NEW_12M",
                        "plan_key": "12months",
                    },
                )
                self.assertEqual(ok_resp.status_code, 200)
                self.assertTrue(ok_resp.json()["paid"])
                self.assertEqual(activate_mock.call_count, 1)

                # Second call is idempotent and does NOT re-activate
                ok_again = client.post(
                    "/api/miniapp/check-crypto",
                    headers={"X-Telegram-Init-Data": init_data},
                    json={
                        "payment_id": new_12m.id,
                        "invoice_id": "INV_NEW_12M",
                        "plan_key": "12months",
                    },
                )
                self.assertEqual(ok_again.status_code, 200)
                self.assertEqual(activate_mock.call_count, 1)

        # Helper unit checks: mismatched amount or payload rejected
        self.assertFalse(
            invoice_matches_payment(
                new_12m,
                {
                    "invoice_id": "INV_NEW_12M",
                    "status": "paid",
                    "asset": "USDT",
                    "amount": "1.69",
                    "payload": f"{new_12m.id}:{tg_id}:12months",
                },
            )
        )
        self.assertFalse(
            invoice_matches_payment(
                new_12m,
                {
                    "invoice_id": "INV_NEW_12M",
                    "status": "paid",
                    "asset": "USDT",
                    "amount": "13.49",
                    "payload": f"{old_paid.id}:{tg_id}:1month",
                },
            )
        )

    async def test_public_endpoints_block_username_enumeration(self):
        secret_tok = "SECRET_TOKEN_XYZ123"
        await crud.create_subscription(
            telegram_id=888001,
            marzban_username="VelTonVPN_victim",
            plan_key="1month",
            subscription_url=f"https://veltonvpn.win/sub/{secret_tok}",
            traffic_limit_bytes=500 * 1024**3,
            expires_at=datetime.utcnow() + timedelta(days=30),
        )
        # Even a legacy DB record whose subscription_url contains /sub/<username>
        await crud.create_subscription(
            telegram_id=888002,
            marzban_username="VelTonVPN_legacy",
            plan_key="1month",
            subscription_url="https://veltonvpn.win/sub/VelTonVPN_legacy",
            traffic_limit_bytes=500 * 1024**3,
            expires_at=datetime.utcnow() + timedelta(days=30),
        )

        with (
            patch("bot.services.subscription_lookup.marzban.get_user", new=AsyncMock(return_value=None)),
            patch("bot.services.subscription_lookup.marzban.resolve_by_token", new=AsyncMock(return_value=None)),
        ):
            with TestClient(app) as client:
                # Username enumeration blocked on /sub/ (both browser and raw VPN client)
                self.assertEqual(client.get("/sub/VelTonVPN_victim").status_code, 404)
                self.assertEqual(client.get("/sub/veltonvpn_victim?raw=1").status_code, 404)
                self.assertEqual(client.get("/sub/VelTonVPN_legacy?raw=1").status_code, 404)

                # Username enumeration blocked on public /subscription page
                page_user = client.get("/subscription", params={"q": "VelTonVPN_victim"})
                self.assertEqual(page_user.status_code, 200)
                self.assertIn("не найдена", page_user.text)

                page_legacy = client.get(
                    "/subscription",
                    params={"q": "https://veltonvpn.win/sub/VelTonVPN_legacy"},
                )
                self.assertEqual(page_legacy.status_code, 200)
                self.assertIn("не найдена", page_legacy.text)

                # Real secret token STILL works on /sub/{token} and /subscription
                ok_sub = client.get(f"/sub/{secret_tok}")
                self.assertEqual(ok_sub.status_code, 200)
                self.assertEqual(ok_sub.headers.get("referrer-policy"), "same-origin")
                self.assertEqual(ok_sub.headers.get("x-content-type-options"), "nosniff")

                ok_page = client.get("/subscription", params={"q": secret_tok})
                self.assertEqual(ok_page.status_code, 200)
                self.assertIn("VelTonVPN_victim", ok_page.text)

                # Admin lookup STILL works by username
                from web.auth import require_admin
                app.dependency_overrides[require_admin] = lambda: "admin"
                try:
                    admin_res = client.get("/api/subscription/lookup", params={"q": "VelTonVPN_victim"})
                    self.assertEqual(admin_res.status_code, 200)
                    self.assertTrue(admin_res.json()["found"])
                    self.assertEqual(admin_res.json()["username"], "VelTonVPN_victim")
                finally:
                    app.dependency_overrides.clear()

    async def test_admin_login_rate_limit_secure_cookie_and_no_store(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(settings, "web_admin_state_dir", tmp), \
                TestClient(app, base_url="https://testserver") as client:
            salt = secrets.token_bytes(32)
            code = admin_security.totp(admin_security._seed(salt), int(time.time()) // 30)
            recovery = admin_security.enroll(salt, code)
            headers = {"X-Real-IP": "198.51.100.77"}
            for _ in range(admin_security.IP_LIMIT):
                resp = client.post(
                    "/admin-panel/login",
                    data={"username": "admin", "password": "wrong"},
                    headers=headers,
                )
                self.assertEqual(resp.status_code, 401)
                self.assertEqual(resp.headers.get("cache-control"), "no-store")

            blocked = client.post(
                "/admin-panel/login",
                data={"username": "admin", "password": settings.web_admin_password, "code": recovery[0]},
                headers=headers,
            )
            self.assertEqual(blocked.status_code, 429)

            # Different IP over HTTPS gets Secure cookie
            ok = client.post(
                "/admin-panel/login",
                data={"username": "admin", "password": settings.web_admin_password, "code": recovery[0]},
                headers={"X-Real-IP": "198.51.100.88", "X-Forwarded-Proto": "https"},
                follow_redirects=False,
            )
            self.assertEqual(ok.status_code, 302)
            set_cookie = ok.headers.get("set-cookie", "")
            self.assertIn("HttpOnly", set_cookie)
            self.assertIn("Secure", set_cookie)
            self.assertIn("SameSite=strict", set_cookie)
            self.assertEqual(client.get("/api/admin/server-requests").status_code, 200)

    async def test_admin_requires_two_factors_and_live_server_session(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(settings, "web_admin_state_dir", tmp):
            form = {"username": "admin", "password": settings.web_admin_password}
            with TestClient(app) as plain:
                self.assertEqual(plain.post("/admin/login", data=form,
                                            headers={"X-Forwarded-Proto": "https"}).status_code, 403)
            with TestClient(app, base_url="https://testserver", follow_redirects=False) as client:
                self.assertEqual(client.post("/admin/login", data=form).status_code, 503)
                salt = secrets.token_bytes(32)
                step = int(time.time()) // 30
                seed = admin_security._seed(salt)
                recovery = admin_security.enroll(salt, admin_security.totp(seed, step))
                self.assertIn('name="code"', client.get("/admin/login").text)
                for data in (form, dict(form, code="invalid"), dict(form, password="wrong", code=recovery[0])):
                    response = client.post("/admin-panel/login", data=data)
                    self.assertEqual(response.status_code, 401)
                    self.assertNotIn("set-cookie", response.headers)
                api = "/api/admin/server-requests"
                self.assertEqual(client.get(api).status_code, 401)
                self.assertEqual(client.get("/api/subscription/lookup?q=demo").status_code, 401)
                self.assertEqual(client.delete("/api/admin/subscription/1").status_code, 401)
                self.assertEqual(client.post("/api/admin/reset-traffic/1").status_code, 401)
                self.assertEqual(client.get("/admin-panel").status_code, 302)
                self.assertEqual(client.get(api, headers={"Authorization": "Bearer old.signature"}).status_code, 401)
                data = dict(form, code=admin_security.totp(seed, step + 1))
                self.assertEqual(client.post("/admin/login", data=data).status_code, 302)
                self.assertEqual(client.get(api).status_code, 200)
                token = client.cookies[web_auth.COOKIE_NAME]
                client.cookies.clear()
                self.assertEqual(client.post("/admin-panel/login", data=data).status_code, 401)
                headers = {"Authorization": "Bearer " + token}
                self.assertEqual(client.get(api, headers=headers).status_code, 200)
                self.assertEqual(client.post("/admin/logout", headers=headers).status_code, 303)
                self.assertEqual(client.get(api, headers=headers).status_code, 401)
                self.assertEqual(client.post("/admin/login", data=dict(form, code=recovery[0])).status_code, 302)
                admin_security.revoke()
                self.assertEqual(client.get(api).status_code, 401)

    async def test_atomic_promo_claim_prevents_double_use(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "promo_test.db"
            file_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", echo=False)
            file_session_factory = async_sessionmaker(
                file_engine, class_=AsyncSession, expire_on_commit=False
            )
            try:
                async with file_engine.begin() as conn:
                    await conn.run_sync(models.Base.metadata.create_all)

                with patch.object(crud, "async_session", file_session_factory):
                    promo = await crud.create_promo_code(
                        code="ONCEONLY",
                        reward_type="days",
                        max_uses=5,
                        reward_days=3,
                    )
                    first, second = await asyncio.gather(
                        crud.claim_promo_code(promo.id, 999001),
                        crud.claim_promo_code(promo.id, 999001),
                    )
                    self.assertEqual(sorted([first or "ok", second or "ok"]), ["already_used", "ok"])

                    # Release rolls back usage and counter
                    await crud.release_promo_claim(promo.id, 999001)
                    refreshed = await crud.get_promo_code("ONCEONLY")
                    assert refreshed is not None
                    self.assertEqual(refreshed.used_count, 0)
                    self.assertIsNone(await crud.claim_promo_code(promo.id, 999001))
            finally:
                await file_engine.dispose()

    def test_settings_ignores_extra_deploy_env_keys(self):
        cfg = Settings(
            _env_file=None,
            deploy_server="root@198.51.100.1",
            deploy_port="22",
            deploy_jump="root@198.51.100.2",
        )
        self.assertIsInstance(cfg, Settings)


if __name__ == "__main__":
    unittest.main()
