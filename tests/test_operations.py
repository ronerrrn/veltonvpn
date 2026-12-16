import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bot.config import settings
from bot.database import crud, models
from bot.handlers import feedback
from bot.services import operations, trial
from bot.services.dashboard import dashboard
from web.app import app
from web.routes.mini_auth import verify_telegram_init_data


class Operations(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.run_sync(models.Base.metadata.create_all)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        self.enterContext(patch.object(crud, "async_session", sessions))
        self.enterContext(patch.object(settings, "admin_ids", [42]))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://test/api/miniapp/admin/",
        ))
        self.uid = 42
        self.enterContext(patch.dict(app.dependency_overrides, {
            verify_telegram_init_data: lambda: {"id": self.uid},
        }))
        await crud.get_or_create_user(123, username="Client", eligible_for_trial=True)

    async def test_empty_dashboard(self):
        from sqlalchemy import delete
        async with crud.async_session() as db, db.begin():
            await db.execute(delete(models.User))
        self.assertEqual((await dashboard())["renewed"], 0)

    async def test_access(self):
        self.uid = 123
        for path in ["overview", "history/log", "history/feedback", "user?q=123", "audience?group=all"]:
            self.assertEqual((await self.client.get(path)).status_code, 403)
        for path in ["grant", "promo", "broadcast"]:
            self.assertEqual((await self.client.post(path, json={})).status_code, 403)
        with patch.dict(app.dependency_overrides, {}, clear=True):
            self.assertEqual((await self.client.get("overview")).status_code, 401)

    async def test_grant_audit_and_promo(self):
        req = dict(user_id=123, amount=23, kind="bonus", request_id=str(uuid4()))
        self.assertEqual((await self.client.post("grant", json=req)).status_code, 200)
        self.assertEqual((await self.client.post("grant", json=req)).status_code, 409)
        self.assertEqual((await self.client.get("user?q=@client")).json()["balance"], 23)
        req = dict(code="Velton", days=10, traffic=500, uses=2, request_id=str(uuid4()))
        self.assertEqual((await self.client.post("promo", json=req)).status_code, 200)
        self.assertEqual((await crud.get_promo_code("VELTON")).max_uses, 2)
        log = (await self.client.get("history/log")).json()
        self.assertEqual([r["user"] for r in log], [42, 42])

    async def test_broadcast(self):
        preview = (await self.client.get("audience?group=inactive")).json()
        self.assertEqual(preview["count"], 1)
        body = dict(request_id=str(uuid4()), group="inactive", audience=preview["audience"], message="hello")
        with patch("web.routes.mini_admin.deliver", new_callable=AsyncMock) as send:
            await crud.get_or_create_user(124)
            self.assertEqual((await self.client.post("broadcast", json=body)).status_code, 409)
            send.assert_not_called()
            body["audience"] = (await self.client.get("audience?group=inactive")).json()["audience"]
            self.assertEqual((await self.client.post("broadcast", json=body)).status_code, 200)
            self.assertEqual(send.await_args.args[0], [123, 124])

    async def test_expiry_and_trial_analytics(self):
        sub = await crud.create_subscription(123, "trial1", "trial", "", 100, datetime.utcnow()-timedelta(days=1))
        self.assertIsNone(await crud.get_active_subscription(123))
        self.assertEqual(await crud.count_active_subscriptions(), 0)
        async with crud.async_session() as db, db.begin():
            db.add(models.TrialGrant(telegram_id=123, started_at=sub.created_at-timedelta(days=3)))
        await crud.create_payment(123, "1month", "stars", 115, "XTR", status="paid")
        await crud.create_payment(123, "1month", "cryptobot", 1.69, "USDT", status="paid")
        await crud.create_payment(123, "1month", "promo", 0, "FREE", status="paid")
        report = (await self.client.get("overview")).json()
        self.assertEqual(report["converted"], 1)
        self.assertEqual(report["repeat"], 1)
        self.assertEqual(report["series"][-1]["sales"], 2)
        self.assertEqual(report["revenue"]["today"], {"USDT":"1.69", "XTR":"115.00"})

    async def test_trial_race(self):
        async def panel_create(**kw):
            await crud.create_payment(123, "1month", "stars", 115, "XTR", status="paid")
            return dict(expire=2100000000, subscription_url="https://test/sub/abc123")
        with patch.object(trial, "marzban", AsyncMock()) as panel:
            panel.create_user.side_effect = panel_create
            panel.get_user.return_value = {"note": "VelTon trial 123"}
            self.assertIsNone(await trial.activate_trial(123))
            panel.delete_user.assert_awaited_once()
            self.assertEqual((await dashboard())["trials"], 0)

    async def test_crypto(self):
        p = await crud.create_payment(123, "1month", "cryptobot", 1.69, "USDT", external_id="27")
        invoice = dict(invoice_id=27, status="paid", amount="1.69", asset="USDT", payload="wrong")
        bot = AsyncMock()
        with (patch.object(operations.cryptobot, "token", "test"),
              patch.object(operations.cryptobot, "check_invoice", return_value=invoice),
              patch.object(operations, "activate_subscription") as activate):
            with self.assertRaises(operations.CheckError):
                await operations.reconcile_crypto(bot)
            activate.assert_not_called()
            invoice["payload"] = f"{p.id}:123:1month"
            await operations.reconcile_crypto(bot)
            await operations.reconcile_crypto(bot)
            activate.assert_awaited_once()
            self.assertEqual((await crud.get_payment_by_id(p.id)).status, "paid")
            bot.send_message.assert_awaited_once()

    async def test_canceled_crypto_invoice_clears_alert_without_activation(self):
        payment = await crud.create_payment(
            123, "1month", "cryptobot", 1.69, "USDT", external_id="27",
        )
        invoice = dict(invoice_id=27, status="paid", amount="1.69", asset="USDT", payload="wrong")
        bot = AsyncMock()

        async def reconcile():
            return await operations.reconcile_crypto(bot)

        with (patch.object(operations.cryptobot, "token", "test"),
              patch.object(operations.cryptobot, "check_invoice", return_value=invoice) as lookup,
              patch.object(operations, "activate_subscription") as activate):
            await operations.report(bot, "CryptoBot", reconcile)
            failed = (await self.client.get("overview")).json()["checks"][0]
            self.assertFalse(failed["ok"])
            self.assertIn(str(payment.id), failed["detail"])
            bot.send_message.assert_awaited_once()

            await crud.update_payment_status(payment.id, "canceled")
            invoice["payload"] = f"{payment.id}:123:1month"
            await operations.report(bot, "CryptoBot", reconcile)
            await operations.report(bot, "CryptoBot", reconcile)

        lookup.assert_awaited_once_with("27")
        activate.assert_not_called()
        self.assertEqual((await crud.get_payment_by_id(payment.id)).status, "canceled")
        self.assertIsNone(await crud.get_active_subscription(123))
        recovered = (await self.client.get("overview")).json()["checks"][0]
        self.assertTrue(recovered["ok"])
        self.assertEqual(bot.send_message.await_count, 2)
        self.assertEqual([call.args[0] for call in bot.send_message.await_args_list], [42, 42])

    async def test_matching_marzban_limit_clears_subscription_alert(self):
        sub = await crud.create_subscription(123, "sub", "1month", "", 100, None)
        remote_user = dict(username="sub", status=sub.status, expire=0, data_limit=200)
        bot = AsyncMock()
        name = "Подписки"
        with patch.object(operations.marzban, "get_users", return_value=[remote_user]):
            await operations.report(bot, name, operations.audit_subscriptions)
            failed = (await self.client.get("overview")).json()["checks"][0]
            self.assertFalse(failed["ok"])
            self.assertIn(f"#{sub.id} лимит", failed["detail"])
            bot.send_message.assert_awaited_once()

            remote_user["data_limit"] = sub.traffic_limit_bytes
            await operations.report(bot, name, operations.audit_subscriptions)
            await operations.report(bot, name, operations.audit_subscriptions)

        recovered = (await self.client.get("overview")).json()["checks"][0]
        self.assertTrue(recovered["ok"])
        self.assertEqual(bot.send_message.await_count, 2)

    async def test_feedback_command(self):
        from aiogram.types import Message
        message = Message.model_validate({
            "message_id": 1, "date": 1900000000, "text": "/feedback",
            "chat": {"id": 123, "type": "private"},
            "from": {"id": 123, "first_name": "Test", "is_bot": False},
        })
        with patch.object(Message, "answer", new_callable=AsyncMock) as answer:
            await feedback.router.propagate_event("message", message, bot=AsyncMock(), state=AsyncMock())
            self.assertEqual(len(answer.await_args.kwargs["reply_markup"].inline_keyboard), 3)

    async def test_admin_days_traffic(self):
        await crud.create_subscription(123, "sub", "1month", "", 100, None)
        with patch("web.routes.mini_admin.extend_subscription") as extend:
            for kind, args in [("days", (10, 0)), ("traffic", (0, 10 * 1024**3))]:
                response = await self.client.post("grant", json=dict(
                    request_id=str(uuid4()), user_id=123, kind=kind, amount=10,
                ))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(extend.await_args.args[1:], args)

    async def test_legacy_audit(self):
        from bot.services.audit import record_admin
        await record_admin("manager", "Продление", "#3")
        await record_admin(42, "Бонусы", "+10")
        rows = (await self.client.get("history/log")).json()
        self.assertEqual([row["user"] for row in rows], [42, "Веб"])

    async def test_feedback(self):
        msg, state = AsyncMock(), AsyncMock()
        msg.from_user.id = 123
        msg.text = "<test>"
        state.get_data.return_value = {"category": "idea"}
        await feedback.submit(msg, state)
        await feedback.submit(msg, state)
        rows = (await self.client.get("history/feedback")).json()
        self.assertEqual([r["text"] for r in rows], ["<test>"])
        msg.bot.send_message.assert_awaited_once()

    async def test_site_one_timeout_then_ok_is_silent(self):
        bot = AsyncMock()
        check = AsyncMock(side_effect=[TimeoutError(), "OK"])
        for _ in range(2):
            await operations.report(bot, "Сайт", check)
            bot.send_message.assert_not_awaited()

    async def test_site_four_timeouts_then_two_successes(self):
        bot = AsyncMock()
        check = AsyncMock(side_effect=[TimeoutError() for _ in range(4)] + ["OK", "OK"])
        for expected in [0, 0, 1, 1, 2, 2]:
            await operations.report(bot, "Сайт", check)
            self.assertEqual(bot.send_message.await_count, expected)
        self.assertEqual([c.args[1] for c in bot.send_message.await_args_list], [
            "Проблема · Сайт\nTimeoutError", "Восстановлено · Сайт\nOK",
        ])

    async def test_site_recovery_only_for_notified_admins(self):
        bot = AsyncMock()
        bot.send_message.side_effect = [None, RuntimeError(), None]
        check = AsyncMock(side_effect=[TimeoutError(), TimeoutError(), TimeoutError(), "OK"])
        with patch.object(settings, "admin_ids", [42, 43]):
            for _ in range(4):
                await operations.report(bot, "Сайт", check)
        self.assertEqual([c.args[0] for c in bot.send_message.await_args_list], [42, 43, 42])

    async def test_other_errors_and_checks_still_alert_immediately(self):
        bot = AsyncMock()
        for name, error in [("Сайт", ValueError()), ("API", TimeoutError())]:
            await operations.report(bot, name, AsyncMock(side_effect=error))
            bot.send_message.assert_awaited_once()
            bot.reset_mock()

    async def test_monitor_transitions(self):
        bot = AsyncMock()
        await crud.create_subscription(123, "missing", "trial", "", 100, None)
        with patch.object(operations.marzban, "get_users", return_value=[]):
            for _ in range(2):
                await operations.report(bot, "test", operations.audit_subscriptions)
        await operations.report(bot, "test", AsyncMock(return_value="OK"))
        self.assertEqual(bot.send_message.await_count, 2)
        async with crud.async_session() as db:
            self.assertTrue((await db.scalar(select(models.Health))).ok)

    async def test_nodes(self):
        nodes = [dict(name="A", status="connected"), dict(name="B", status="disabled")]
        with patch.object(operations.marzban, "get_nodes", return_value=nodes):
            self.assertEqual(await operations.node_check(), "A")
            nodes[0]["status"] = "error"
            with self.assertRaisesRegex(operations.CheckError, "A"):
                await operations.node_check()

    def test_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "copies"
            target.mkdir()
            for day in range(1, 16):
                (target / f"velton-2000-01-{day:02}.db").touch()
            path = Path(folder) / "source.db"
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("CREATE TABLE t AS SELECT 42 AS value")
                db.commit()
                name = operations.backup_database("sqlite:///" + path.as_posix(), target)
                with closing(sqlite3.connect(target/name)) as copy:
                    self.assertEqual(copy.execute("SELECT value FROM t").fetchone()[0], 42)
            self.assertEqual(len(list(target.glob("*.db"))), 14)
