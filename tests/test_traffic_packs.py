import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bot.database import crud
from bot.database.models import Base, Payment, User
from bot.database.payments import TrafficUnavailable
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
