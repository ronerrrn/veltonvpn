import unittest
from unittest.mock import AsyncMock, patch

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bot.database import crud
from bot.database.models import Base
from bot.services import fulfillment as service


class Payments(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.sessions = async_sessionmaker(engine, expire_on_commit=False)
        self.enterContext(patch.object(crud, "async_session", self.sessions))
        self.remote = self.enterContext(patch.object(service, "marzban", AsyncMock()))
        self.remote.get_subscription_url.return_value = "https://example.org/sub"
        payment = await crud.create_payment(42, "1month", "stars", 100, "XTR")
        await crud.claim_payment_for_activation(payment.id, charge_id="charge")
        self.args = (payment.id, 42, "1month", 30, 500)

    async def test_creation_timeout(self):
        self.remote.get_user.return_value = None
        self.remote.create_user.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            await service.fulfill(*self.args)
        saved = self.remote.create_user.await_args.kwargs
        self.remote.get_user.return_value = saved
        job = await service.fulfill(*self.args)
        self.assertEqual(job.username, saved["username"])
        self.remote.create_user.assert_awaited_once()

    async def test_retry_after_remote_success(self):
        await crud.create_subscription(42, "existing", "1month", "old", 100, None)
        self.remote.get_user.return_value = {"expire": 2100000000, "data_limit": 100}
        with patch.object(service, "finish", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                await service.fulfill(*self.args)
        await service.fulfill(*self.args)
        await service.fulfill(*self.args)
        first, retry = self.remote.modify_user.await_args_list
        self.assertEqual(first, retry)
        self.assertEqual(first.args[1]["expire"], 2100000000 + 30 * 86400)
        self.assertEqual((await crud.get_active_subscription(42)).traffic_limit_bytes, 600)

    async def test_debit_rollback_and_refund(self):
        from sqlalchemy.exc import IntegrityError
        await crud.get_or_create_user(42)
        await crud.add_bonus_balance(42, 100)
        with self.assertRaises(IntegrityError):
            await crud.create_payment(42, None, "bonus", 0, "RUB", bonus_spent=80)
        self.assertEqual(await crud.get_bonus_balance(42), 100)
        payment = await crud.create_payment(42, "1month", "bonus", 0, "RUB", bonus_spent=80)
        with self.assertRaises(crud.InsufficientBonus):
            await crud.create_payment(42, "1month", "bonus", 0, "RUB", bonus_spent=80)
        self.assertEqual(await crud.get_bonus_balance(42), 20)
        self.assertEqual(await crud.refund_payment_bonus(payment.id), 80)
        self.assertEqual(await crud.refund_payment_bonus(payment.id), 0)
        self.assertEqual(await crud.get_bonus_balance(42), 100)

    async def test_manual_extension_sync(self):
        from bot.services.activation import extend_subscription
        from bot.services.subscription_lookup import sync_sub_from_marzban_data
        sub = await crud.create_subscription(42, "user", "promo", "old", 100, None)
        with patch("bot.services.activation.marzban", self.remote):
            self.remote.extend_user.return_value = {"expire": 2100000000, "data_limit": 400}
            await extend_subscription(sub, 10, 300, "1month")
        saved = await crud.get_active_subscription(42)
        self.assertEqual((saved.plan_key, saved.traffic_limit_bytes), ("1month", 400))
        await sync_sub_from_marzban_data(saved, {"data_limit": 700})
        self.assertEqual((await crud.get_active_subscription(42)).traffic_limit_bytes, 700)

    async def test_unix_expiry(self):
        from bot.services.marzban import marzban
        with (
            patch("bot.services.marzban.time.time", return_value=1900000000),
            patch.object(marzban, "get_active_inbounds", return_value=({}, {})),
            patch.object(marzban, "_request", return_value={}) as request,
            patch.object(marzban, "get_user", return_value={"expire": 1}),
            patch.object(marzban, "modify_user") as modify,
        ):
            await marzban.create_user("test", 2, 100)
            await marzban.extend_user("test", 2)
            self.assertEqual(request.await_args.kwargs["json_data"]["expire"], 1900172800)
            self.assertEqual(modify.await_args.args[1]["expire"], 1900172800)

    async def test_recover_only_stale_confirmed_payments(self):
        from bot.services.activation import recover_payments
        from bot.database.models import Payment
        from datetime import datetime
        payment_id = self.args[0]
        unpaid = await crud.create_payment(43, "1month", "stars", 100, "XTR")
        self.assertFalse(await crud.claim_payment_for_activation(unpaid.id, recovery=True))
        with self.assertRaises(ValueError):
            await service.reserve(unpaid.id, 43, "1month")
        self.assertFalse(await crud.claim_payment_for_activation(payment_id, recovery=True))
        async with self.sessions() as db, db.begin():
            payment = await db.get(Payment, payment_id)
            payment.updated_at = datetime(2025, 1, 1)
        self.remote.get_user.return_value = None
        await recover_payments()
        await recover_payments()
        payment = await crud.get_payment_by_id(payment_id)
        self.assertEqual((payment.status, payment.telegram_charge_id), ("paid", "charge"))
        self.remote.create_user.assert_awaited_once()

    async def test_two_purchases_for_same_account(self):
        await service.reserve(*self.args[:3])
        second = await crud.create_payment(42, "1month", "stars", 100, "XTR")
        await crud.claim_payment_for_activation(second.id)
        with self.assertRaises(RuntimeError):
            await service.reserve(second.id, 42, "1month")
        self.remote.get_user.return_value = None
        await service.fulfill(*self.args)
        self.assertEqual((await service.reserve(second.id, 42, "1month")).owner, 42)

    async def test_old_processing_payment_needs_manual_reconciliation(self):
        old = await crud.create_payment(7, "1month", "stars", 100, "XTR", status="processing")
        self.assertFalse(await crud.claim_payment_for_activation(old.id, stale_after_seconds=-1))
        with self.assertRaises(ValueError):
            await service.reserve(old.id, 7, "1month")

    async def test_no_phantom_grant_if_panel_is_offline(self):
        from bot.services.activation import create_grant
        with patch("bot.services.activation.marzban", self.remote):
            self.remote.create_user.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                await create_grant(42, "promo", 3, 500)
            self.assertIsNone(await crud.get_active_subscription(42))
            self.remote.create_user.side_effect = None
            self.remote.create_user.return_value = {
                "expire": 2100000000, "data_limit": 600, "subscription_url": "https://example.org"
            }
            sub = await create_grant(42, "promo", 3, 500)
            self.assertEqual(sub.traffic_limit_bytes, 600)
