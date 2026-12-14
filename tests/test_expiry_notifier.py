"""Tests for Telegram subscription expiry notifications (24h, 10h, 1h)."""

from datetime import datetime, timedelta
import sys
from pathlib import Path
import types
from unittest.mock import AsyncMock, patch
import unittest

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

try:
    import aiogram  # noqa: F401
except ModuleNotFoundError:
    aiogram_mod = types.ModuleType("aiogram")
    aiogram_types = types.ModuleType("aiogram.types")

    class _StubObj:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    aiogram_types.InlineKeyboardButton = _StubObj
    aiogram_types.InlineKeyboardMarkup = _StubObj
    aiogram_types.WebAppInfo = _StubObj
    aiogram_mod.types = aiogram_types
    sys.modules["aiogram"] = aiogram_mod
    sys.modules["aiogram.types"] = aiogram_types

from bot.config import settings
from bot.database import crud, models
from bot.services.expiry_notifier import check_expiring_subscriptions


class ExpiryNotifierTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch("bot.services.expiry_notifier.marzban.get_users", return_value=[]))
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
        async with self.engine.begin() as conn:
            await conn.run_sync(models.Base.metadata.create_all)
        self.session_factory = async_sessionmaker(
            self.engine, class_=AsyncSession, expire_on_commit=False
        )
        self._orig_crud_session = crud.async_session
        crud.async_session = self.session_factory

    async def asyncTearDown(self):
        crud.async_session = self._orig_crud_session
        await self.engine.dispose()

    async def test_24h_10h_1h_progression_and_renewal_reset(self):
        now = datetime(2026, 12, 13, 12, 0, 0)
        expires_at = now + timedelta(hours=23, minutes=30)

        async with self.session_factory() as session:
            sub = models.Subscription(
                telegram_id=1001,
                marzban_username="VelTonVPN_1001",
                plan_key="1month",
                status="active",
                expires_at=expires_at,
            )
            expired_sub = models.Subscription(
                telegram_id=1002,
                marzban_username="VelTonVPN_1002",
                plan_key="1month",
                status="active",
                expires_at=now - timedelta(minutes=5),
            )
            disabled_sub = models.Subscription(
                telegram_id=1003,
                marzban_username="VelTonVPN_1003",
                plan_key="1month",
                status="disabled",
                expires_at=now + timedelta(hours=5),
            )
            session.add_all([sub, expired_sub, disabled_sub])
            await session.commit()
            await session.refresh(sub)
            sub_id = sub.id

        bot = AsyncMock()
        bot.send_message = AsyncMock()

        # 1. At ~23.5h remaining -> 1 day notification
        sent = await check_expiring_subscriptions(bot, now=now)
        self.assertEqual(sent, 1)
        self.assertEqual(bot.send_message.call_count, 1)
        kwargs = bot.send_message.call_args.kwargs
        self.assertEqual(kwargs["chat_id"], 1001)
        self.assertIn("1 день", kwargs["text"])

        btn = kwargs["reply_markup"].inline_keyboard[0][0]
        self.assertEqual(btn.text, "🛒 Оплатить подписку")
        self.assertIsNotNone(btn.web_app)
        self.assertEqual(btn.web_app.url, f"{settings.site_domain.rstrip('/')}/app?tab=pay")
        self.assertEqual(btn.style, "success")

        # Duplicate check at same time sends nothing
        self.assertEqual(await check_expiring_subscriptions(bot, now=now), 0)

        # 2. At ~9.5h remaining -> 10 hours notification
        sent_10h = await check_expiring_subscriptions(bot, now=expires_at - timedelta(hours=9, minutes=30))
        self.assertEqual(sent_10h, 1)
        self.assertIn("10 часов", bot.send_message.call_args.kwargs["text"])
        self.assertEqual(
            await check_expiring_subscriptions(bot, now=expires_at - timedelta(hours=9, minutes=20)),
            0,
        )

        # 3. At ~45m remaining -> 1 hour notification
        sent_1h = await check_expiring_subscriptions(bot, now=expires_at - timedelta(minutes=45))
        self.assertEqual(sent_1h, 1)
        self.assertIn("меньше чем через час", bot.send_message.call_args.kwargs["text"])
        self.assertEqual(
            await check_expiring_subscriptions(bot, now=expires_at - timedelta(minutes=30)),
            0,
        )

        # 4. Renewal resets notification flags
        new_expiry = expires_at + timedelta(days=30)
        await crud.set_subscription_expiry(sub_id, new_expiry)
        refreshed = await crud.get_subscription_by_id(sub_id)
        assert refreshed is not None
        self.assertFalse(refreshed.notified_24h)
        self.assertFalse(refreshed.notified_10h)
        self.assertFalse(refreshed.notified_1h)

        # Next cycle at 23h before new_expiry fires again
        sent_again = await check_expiring_subscriptions(bot, now=new_expiry - timedelta(hours=23))
        self.assertEqual(sent_again, 1)

    async def test_late_start_sends_only_most_urgent_threshold(self):
        now = datetime(2026, 12, 13, 12, 0, 0)
        async with self.session_factory() as session:
            sub = models.Subscription(
                telegram_id=2001,
                marzban_username="VelTonVPN_2001",
                plan_key="1month",
                status="active",
                expires_at=now + timedelta(hours=8),
            )
            session.add(sub)
            await session.commit()
            await session.refresh(sub)
            sub_id = sub.id

        bot = AsyncMock()
        bot.send_message = AsyncMock()

        sent = await check_expiring_subscriptions(bot, now=now)
        self.assertEqual(sent, 1)
        self.assertIn("10 часов", bot.send_message.call_args.kwargs["text"])

        refreshed = await crud.get_subscription_by_id(sub_id)
        assert refreshed is not None
        self.assertTrue(refreshed.notified_24h)
        self.assertTrue(refreshed.notified_10h)
        self.assertFalse(refreshed.notified_1h)

    async def test_manual_marzban_expiry_sync_triggers_notification(self):
        from datetime import timezone
        from unittest.mock import patch

        now = datetime(2026, 12, 13, 12, 0, 0)
        far_future = now + timedelta(days=978)
        panel_expiry = now + timedelta(hours=9, minutes=8)

        async with self.session_factory() as session:
            sub = models.Subscription(
                telegram_id=3001,
                marzban_username="VelTonVPN_3001",
                plan_key="1month",
                status="active",
                expires_at=far_future,
            )
            session.add(sub)
            await session.commit()
            await session.refresh(sub)
            sub_id = sub.id

        marzban_users = [
            {
                "username": "VelTonVPN_3001",
                "status": "active",
                "expire": int(panel_expiry.replace(tzinfo=timezone.utc).timestamp()),
            }
        ]
        bot = AsyncMock()
        bot.send_message = AsyncMock()

        with patch(
            "bot.services.expiry_notifier.marzban.get_users",
            new=AsyncMock(return_value=marzban_users),
        ):
            sent = await check_expiring_subscriptions(bot, now=now)

        self.assertEqual(sent, 1)
        self.assertIn("10 часов", bot.send_message.call_args.kwargs["text"])

        refreshed = await crud.get_subscription_by_id(sub_id)
        assert refreshed is not None
        self.assertEqual(refreshed.expires_at, panel_expiry)
        self.assertTrue(refreshed.notified_10h)


if __name__ == "__main__":
    unittest.main()
