import asyncio
import tempfile
import unittest
from types import SimpleNamespace

from fastapi import HTTPException
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bot.database import crud
from bot.database.models import Base, Payment, User
from bot.database.payments import TrafficUnavailable
from bot.handlers import subscription
from web.routes import mini_payments as api, platega as webhook
from bot.services import activation, fulfillment, operations
from bot.services.subscription_lookup import sync_sub_from_marzban_data

GB = 1024**3


class TrafficPacks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test.db"
        engine = create_async_engine(f"sqlite+aiosqlite:///{path.as_posix()}")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.sessions = async_sessionmaker(engine, expire_on_commit=False)
        self.enterContext(patch.object(crud, "async_session", self.sessions))
        self.enterContext(patch("bot.services.referral.send_message", new=AsyncMock()))
        self.panel = self.enterContext(patch.object(fulfillment, "marzban", AsyncMock()))
        self.enterContext(patch.object(operations, "marzban", self.panel))
        self.enterContext(patch("bot.services.payment.marzban", self.panel))
        await crud.get_or_create_user(10)
        await crud.get_or_create_user(11, referred_by=10)
        self.end = datetime.utcnow() + timedelta(days=3)
        self.sub = await crud.create_subscription(11, "existing", "trial", "original", 50*GB, self.end)
        await crud.update_subscription_status(self.sub.id, "limited")
        self.remote = dict(username="existing", data_limit=50*GB, used_traffic=50*GB,
                           expire=int(self.end.replace(tzinfo=timezone.utc).timestamp()), status="limited")
        self.panel.get_user.side_effect = lambda name: self.remote.copy()
        self.panel.get_users.side_effect = lambda: [self.remote.copy()]
        self.panel.modify_user.side_effect = self.modify

    def modify(self, name, changes):
        self.assertEqual(name, "existing")
        self.assertLessEqual(changes.keys(), {"data_limit", "status"})
        self.remote.update(changes)
        return self.remote.copy()

    async def order(self, key="traffic250"):
        payment = await crud.create_payment(11, key, "stars", 67 if key == "traffic250" else 101, "XTR")
        self.assertTrue(await crud.claim_payment_for_activation(payment.id))
        return payment

    async def settle(self, p):
        return await activation.activate_subscription(11, p.plan_key, payment_id=p.id)

    async def test_limited_trial_replay_and_stale_sync(self):
        stale = await crud.get_active_subscription(11, include_limited=True)
        old = self.remote.copy()
        p = await self.order()
        result = await self.settle(p)
        self.assertIn("250 ГБ", activation.format_activation_message(result))
        self.assertFalse(await crud.claim_payment_for_activation(p.id))
        await self.settle(p)
        await sync_sub_from_marzban_data(stale, old)
        sub = await crud.get_active_subscription(11)
        self.assertEqual((sub.plan_key, sub.subscription_url, sub.expires_at), ("trial", "original", self.end))
        self.assertEqual((sub.traffic_limit_bytes, self.remote["used_traffic"]), (300*GB, 50*GB))
        self.assertEqual(self.remote["status"], "active")
        self.panel.modify_user.assert_awaited_once()
        self.panel.create_user.assert_not_awaited()
        self.assertEqual(await crud.get_bonus_balance(10), 10)
        self.assertFalse((await crud.get_user(11)).referral_bonus_awarded)
        await operations.audit_subscriptions()

    async def test_concurrent_purchases(self):
        a, b = await self.order(), await self.order("traffic500")
        await asyncio.gather(self.settle(a), self.settle(b))
        self.assertEqual(self.remote["data_limit"], 800*GB)
        self.assertEqual(await crud.get_bonus_balance(10), 25)
        await operations.audit_subscriptions()

    async def test_recover_after_lost_response_and_revshare(self):
        async with self.sessions() as db, db.begin():
            (await db.get(User, 1)).is_advertiser = True
        p = await self.order("traffic500")

        def timeout(name, changes):
            self.modify(name, changes)
            raise TimeoutError

        self.panel.modify_user.side_effect = timeout
        with self.assertRaises(TimeoutError):
            await self.settle(p)
        await operations.audit_subscriptions()
        async with self.sessions() as db, db.begin():
            (await db.get(Payment, p.id)).updated_at = datetime.utcnow() - timedelta(hours=1)
        await activation.recover_payments()
        await self.settle(p)
        self.panel.modify_user.assert_awaited_once()
        self.assertEqual((await crud.get_payment_by_id(p.id)).status, "paid")
        self.assertEqual(await crud.get_advertiser_totals(10), {"XTR": 50.5})
        self.assertEqual(await crud.get_bonus_balance(10), 0)
        await operations.audit_subscriptions()
        self.remote["data_limit"] += 1
        with self.assertRaises(operations.CheckError):
            await operations.audit_subscriptions()

    async def test_late_payment_does_not_enable_expired_or_disabled_access(self):
        for status in ("expired", "disabled"):
            await crud.update_subscription_status(self.sub.id, "active")
            p = await self.order()
            self.remote["status"] = status
            await self.settle(p)
            self.assertEqual(self.remote["status"], status)
            self.assertNotIn("status", self.panel.modify_user.await_args.args[1])
            self.assertIsNone(await crud.get_active_subscription(11))
            with self.assertRaises(TrafficUnavailable):
                await self.order()

    async def test_reject_invalid_checkout_and_unconfirmed_orders(self):
        with self.assertRaises(ValueError):
            await crud.create_payment(11, "traffic250", "stars", 1, "XTR")
        p = await crud.create_payment(11, "traffic250", "stars", 67, "XTR")
        with self.assertRaises(ValueError):
            await self.settle(p)
        await crud.sync_subscription(self.sub.id, {"expires_at": datetime.utcnow() - timedelta(days=1)})
        with self.assertRaises(TrafficUnavailable):
            await self.order()
        self.panel.modify_user.assert_not_awaited()

    async def test_bot_stars_and_duplicate_delivery(self):
        actor = SimpleNamespace(id=11, username=None)
        callback = SimpleNamespace(from_user=actor, data="pay:stars:traffic:traffic250",
                                   message=AsyncMock(), answer=AsyncMock())
        await subscription.show_traffic(callback)
        self.assertIn("250 ГБ", callback.message.edit_text.await_args.kwargs[
            "reply_markup"].inline_keyboard[0][0].text)
        await subscription.pay_with_stars(callback)
        invoice = callback.message.answer_invoice.await_args.kwargs
        self.assertEqual(invoice["prices"][0].amount, 67)
        check = SimpleNamespace(from_user=actor, answer=AsyncMock(), invoice_payload=invoice["payload"],
                                currency="XTR", total_amount=1, telegram_payment_charge_id="charge")
        await subscription.process_pre_checkout(check)
        self.assertFalse(check.answer.await_args.kwargs["ok"])
        check.total_amount = 67
        await subscription.process_pre_checkout(check)
        self.assertTrue(check.answer.await_args.kwargs["ok"])
        message = SimpleNamespace(from_user=actor, successful_payment=check, answer=AsyncMock())
        await subscription.process_stars_payment(message)
        await subscription.process_stars_payment(message)
        self.panel.modify_user.assert_awaited_once()
        message.answer.assert_awaited_once()
        self.assertIn("250 ГБ", message.answer.await_args.args[0])

    async def test_mini_crypto_checks_owner_amount_and_replay(self):
        req = api.CreatePaymentRequest(plan_key="traffic500", method="cryptobot")
        with (patch("bot.services.payment.get_bot_username", return_value="example"),
              patch.object(api.cryptobot, "_request", return_value={"invoice_id": 25}) as create):
            result = await api.create_miniapp_payment(req, {"id": 11})
        params = create.await_args.kwargs["params"]
        self.assertEqual(params["amount"], "1.49")
        check = api.CheckCryptoRequest(payment_id=result["payment_id"], invoice_id="25")
        with self.assertRaises(HTTPException):
            await api.check_miniapp_crypto_payment(check, {"id": 10})
        invoice = dict(params, invoice_id=25, status="paid", amount="0.99")
        with patch.object(api.cryptobot, "check_invoice", return_value=invoice):
            with self.assertRaises(HTTPException):
                await api.check_miniapp_crypto_payment(check, {"id": 11})
            invoice["amount"] = "1.49"
            for _ in range(2):
                response = await api.check_miniapp_crypto_payment(check, {"id": 11})
                self.assertTrue(response["paid"])
        self.assertEqual(self.remote["data_limit"], 550*GB)
        self.panel.modify_user.assert_awaited_once()

    async def test_sbp_webhook_replay_and_late_cancel(self):
        req = api.CreatePaymentRequest(plan_key="traffic250", method="sbp")
        provider = api.platega
        with (patch.object(type(provider), "enabled", True),
              patch.object(provider, "_notify_user", new=AsyncMock()),
              patch.object(webhook, "_verify_headers", return_value=True),
              patch.object(provider, "_request", return_value={"id": "test", "url": "test"}) as create):
            result = await api.create_miniapp_payment(req, {"id": 11})
            body = create.await_args.args[2]
            self.assertEqual(body["paymentDetails"]["amount"], 79)
            request = AsyncMock()
            request.json.return_value = dict(body, id="test", status="CONFIRMED")
            for _ in range(2):
                await webhook.platega_callback(request)
            await crud.update_payment_status(result["payment_id"], "canceled")
            self.assertEqual((await crud.get_payment_by_id(result["payment_id"])).status, "paid")
        self.panel.modify_user.assert_awaited_once()
        self.assertEqual(self.remote["data_limit"], 300*GB)

    async def test_reject_unfunded_bonus_unknown_product_and_blocked_user(self):
        for key, method, use_bonus in (("traffic250", "bonus", False), ("traffic500", "bonus", False),
                                       ("traffic123", "stars", False)):
            with self.assertRaises(HTTPException):
                await api.create_miniapp_payment(
                    api.CreatePaymentRequest(plan_key=key, method=method, use_bonus=use_bonus), {"id": 11}
                )
        async with self.sessions() as db, db.begin():
            (await db.get(User, 2)).is_blocked = True
        with self.assertRaises(TrafficUnavailable):
            await self.order()
        self.assertEqual(await crud.get_payments(11), [])

    async def test_pack_bonus(self):
        await crud.add_bonus_balance(11, 198)
        req = api.CreatePaymentRequest(plan_key="traffic250", method="bonus")
        result = await api.create_miniapp_payment(req, {"id": 11})
        self.assertEqual(await crud.get_bonus_balance(11), 119)
        await self.settle(await crud.get_payment_by_id(result["payment_id"]))
        cb = SimpleNamespace(from_user=SimpleNamespace(id=11, username=None), message=AsyncMock(),
                             answer=AsyncMock(), data="plan:traffic:traffic500")
        await subscription.select_plan(cb)
        button = cb.message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0]
        self.assertEqual(button.callback_data, "pay:bonus:traffic:traffic500")
        cb.data = button.callback_data
        await subscription.pay_with_bonus(cb)
        self.assertEqual(await crud.get_bonus_balance(11), 0)
        self.assertEqual(await crud.get_bonus_balance(10), 0)
        self.assertEqual(self.remote["data_limit"], 800*GB)
        self.assertEqual(len(await crud.get_payments(11, status="paid")), 2)

    async def test_partial_bonus(self):
        await crud.add_bonus_balance(11, 29)
        req = api.CreatePaymentRequest(plan_key="traffic250", method="sbp", use_bonus=True)
        with (patch.object(type(api.platega), "enabled", True),
              patch.object(api.platega, "_request", return_value={"id": "test", "url": "test"}) as create):
            result = await api.create_miniapp_payment(req, {"id": 11})
        self.assertEqual(create.await_args.args[2]["paymentDetails"]["amount"], 50)
        self.assertEqual(await crud.get_bonus_balance(11), 0)
        for _ in range(2):
            await api.platega.apply_status(result["payment_id"], "CANCELED")
        self.assertEqual(await crud.get_bonus_balance(11), 29)
        self.panel.modify_user.assert_not_awaited()

    async def test_profile_history_and_sales(self):
        from bot.services.analytics import sales_summary
        from bot.services.dashboard import dashboard
        from web.routes import mini_profile

        with (patch.object(mini_profile, "get_bot_username", return_value="example"),
              patch.object(mini_profile, "_panel_user", side_effect=lambda sub: (self.remote, "mock"))):
            profile = await mini_profile.get_miniapp_profile({"id": 11})
            self.assertFalse(profile["subscription"]["isActive"])
            self.assertTrue(profile["subscription"]["canTopUp"])
            p = await self.order()
            await self.settle(p)
            await crud.update_payment_status(p.id, "paid")
            profile = await mini_profile.get_miniapp_profile({"id": 11})
        self.assertTrue(profile["subscription"]["isActive"])
        self.assertEqual(profile["subscription"]["devicesLimit"], 5)
        self.assertEqual(profile["subscription"]["limitGb"], 300)
        self.assertEqual(profile["payments"][0]["title"], "Трафик +250 ГБ")
        report = await dashboard()
        self.assertEqual((report["renewed"], report["packs"], report["trafficGb"]), (0, 1, 250))
        self.assertEqual(await crud.referral_counts(10), (1, 1))
        self.assertEqual(await crud.count_rewarded_referrals(10), 1)
        summary = (await sales_summary())["currencies"]["XTR"]
        self.assertEqual((summary["packs"], summary["traffic_gb"], summary["pack_revenue"]), (1, 250, 67))

    async def test_panel_vetoes_checkout_before_local_sync(self):
        req = api.CreatePaymentRequest(plan_key="traffic250", method="cryptobot")
        with patch.object(api.cryptobot, "_request") as invoice:
            for changes in ({"status": "disabled"}, {"status": "active", "expire": 1},
                            {"status": "limited", "expire": None, "data_limit": 0}):
                self.remote.update(changes)
                with self.assertRaises(HTTPException) as error:
                    await api.create_miniapp_payment(req, {"id": 11})
                self.assertEqual(error.exception.status_code, 409)
            invoice.assert_not_awaited()
        self.assertEqual(await crud.get_payments(11), [])

    async def test_recovery_after_referrer_changed_program(self):
        p = await self.order()
        await self.settle(p)
        async with self.sessions() as db, db.begin():
            (await db.get(User, 1)).is_advertiser = True
        await self.settle(p)
        self.assertEqual(await crud.get_bonus_balance(10), 10)
        self.assertEqual(await crud.get_advertiser_totals(10), {})
