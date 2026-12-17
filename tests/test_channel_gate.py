"""Channel gate integration tests with isolated SQLite and no Telegram traffic."""
from datetime import datetime, timezone
from types import SimpleNamespace
import time
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from aiogram import Bot, Dispatcher, Router
from aiogram.filters import CommandStart
from aiogram.types import Message, Update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bot.config import settings
from bot.database import crud, models
from bot.handlers import channel_gate, start, subscription
from bot.services import channel, trial
from bot.services.channel import Access
from web.app import app
from web.routes import mini_profile


class ChannelGateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.run_sync(models.Base.metadata.create_all)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        self.enterContext(patch.object(crud, "async_session", sessions))
        for key, value in dict(required_channel_enabled=True, required_channel_username="TestChannel",
                               channel_check_cache_ttl=600, admin_ids=[123]).items():
            self.enterContext(patch.object(settings, key, value))
        self.bot = AsyncMock()
        self.bot.get_chat_member.return_value = SimpleNamespace(status="left")
        self.bot.send_message.return_value = SimpleNamespace(message_id=55)
        self.enterContext(patch.object(app.state, "channel_bot", self.bot, create=True))
        self.enterContext(patch.dict(app.dependency_overrides, {
            mini_profile.verify_telegram_init_data: lambda: {"id": 123},
        }))
        self.enterContext(patch.object(mini_profile, "get_bot_username", AsyncMock(return_value="test_bot")))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://test/api/miniapp/",
        ))
        self.panel = self.enterContext(patch.object(trial, "marzban", AsyncMock()))
        self.panel.create_user.return_value = {
            "expire": int(time.time()) + 259200, "status": "active",
            "subscription_url": "https://test.example/sub/token", "data_limit": 50 * 1024**3,
        }

    async def event(self, status, username="testchannel"):
        event = SimpleNamespace(
            chat=SimpleNamespace(type="channel", username=username),
            new_chat_member=SimpleNamespace(user=SimpleNamespace(id=123), status=status),
            date=datetime.now(timezone.utc),
        )
        await channel_gate.membership_changed(event, self.bot)

    async def test_dispatch_start_referral_join_leave_rejoin(self):
        dp = Dispatcher()
        dp.message.middleware(channel_gate.ChannelGate())
        router = Router()
        router.message.register(start.cmd_start, CommandStart())
        dp.include_router(router)
        ref = await crud.get_or_create_user(456)
        msg = Message(message_id=1, date=int(time.time()), chat={"id":123,"type":"private"},
                      from_user={"id":123,"is_bot":False,"first_name":"Test"},
                      text=f"/start ref_{ref.referral_code}")
        bot = Bot("123456:test")
        self.addAsyncCleanup(bot.session.close)
        with patch.object(bot, "send_message", self.bot.send_message), patch.object(
            bot, "get_chat_member", self.bot.get_chat_member
        ), patch.object(bot.session, "make_request", AsyncMock()) as send:
            await dp.feed_update(bot, Update(update_id=1, message=msg))
            self.assertEqual((await crud.get_user(123)).referred_by, 456)
            self.panel.create_user.assert_not_called()
            await self.event("member", "other")
            self.bot.edit_message_text.assert_not_called()
            await self.event("member")
            self.assertIn("3 дня", self.bot.edit_message_text.await_args.kwargs["text"])
            self.assertEqual(self.bot.edit_message_text.await_args.kwargs["message_id"], 55)
            await dp.feed_update(bot, Update(update_id=2, message=msg))
            self.assertIn("С возвращением", send.await_args.args[1].text)
            await self.event("left")
            self.assertEqual((await self.client.get("me")).status_code, 403)
            self.assertEqual((await crud.get_active_subscription(123)).plan_key, "trial")
            await dp.feed_update(bot, Update(update_id=3, message=msg))
            await self.event("administrator")
            self.assertIn("С возвращением", self.bot.edit_message_text.await_args.kwargs["text"])
            self.panel.create_user.assert_awaited_once()
            self.bot.get_chat_member.assert_awaited_once()

    async def test_admin_and_old_buttons_blocked_but_settlement_allowed(self):
        for path in ["me", "admin/overview", "devices"]:
            self.assertEqual((await self.client.get(path)).status_code, 403)
        for path, body in [("pay", {"plan_key":"1month", "method":"stars"}), ("promo", {"code":"TEST"})]:
            self.assertEqual((await self.client.post(path, json=body)).status_code, 403)
        for path in ("check-crypto", "check-platega"):
            self.assertEqual((await self.client.post(path, json={"payment_id":42})).status_code, 404)
        self.assertIsNone(await crud.get_user(123))
        gate = channel_gate.ChannelGate()
        handler = AsyncMock()
        data = {"bot":self.bot, "handler":SimpleNamespace(callback=start.welcome_menu)}
        callback = AsyncMock(spec=channel_gate.CallbackQuery)
        callback.from_user = SimpleNamespace(id=123)
        callback.message = SimpleNamespace(chat=SimpleNamespace(type="private", id=123))
        callback.answer = AsyncMock()
        await gate(handler, callback, data)
        handler.assert_not_called()
        for target in (start.cmd_paysupport, subscription.process_stars_payment,
                       subscription.check_rub_payment, subscription.check_crypto_payment):
            data["handler"].callback = target
            await gate(handler, callback, data)
        self.assertEqual(handler.await_count, 4)
        self.bot.get_chat_member.assert_awaited_once()

    async def test_precheckout_requires_membership(self):
        checkout = AsyncMock(spec=channel_gate.PreCheckoutQuery)
        checkout.from_user = SimpleNamespace(id=123)
        checkout.answer = AsyncMock()
        handler = AsyncMock()
        data = {"bot": self.bot, "handler": SimpleNamespace(callback=subscription.process_pre_checkout)}
        await channel_gate.ChannelGate()(handler, checkout, data)
        handler.assert_not_called()
        checkout.answer.assert_awaited_once_with(ok=False, error_message=Access.REQUIRED.value)

    async def test_event_during_lookup_overrides_api_and_old_updates(self):
        async def late_response(*args, **kwargs):
            await self.event("left")
            return SimpleNamespace(status="member")

        self.bot.get_chat_member.side_effect = late_response
        self.assertEqual(await channel.check(self.bot, 123), Access.REQUIRED)
        self.assertFalse(await channel.record_event(123, True, time.time() - 60))
        self.assertEqual(await channel.check(self.bot, 123), Access.REQUIRED)
        self.bot.get_chat_member.assert_awaited_once()

    async def test_manual_check_replaces_prompt_and_throttles(self):
        await crud.get_or_create_user(123, eligible_for_trial=True)
        self.assertEqual(await channel.check(self.bot, 123), Access.REQUIRED)
        await channel.remember_prompt(123, 99)
        self.bot.get_chat_member.return_value = SimpleNamespace(status="member")
        callback = SimpleNamespace(from_user=SimpleNamespace(id=123), answer=AsyncMock())
        await channel_gate.verify(callback, self.bot)
        await channel_gate.verify(callback, self.bot)
        self.assertEqual(callback.answer.await_args.args[0], Access.LIMITED.value)
        self.assertEqual(self.bot.get_chat_member.await_count, 2)
        await self.event("member")
        self.bot.edit_message_text.assert_awaited_once()
        self.panel.create_user.assert_awaited_once()

    async def test_web_manual_refresh_and_shared_cache(self):
        self.assertEqual((await self.client.get("me")).status_code, 403)
        self.bot.get_chat_member.return_value = SimpleNamespace(status="creator")
        self.assertEqual((await self.client.get("me?check_channel=1")).status_code, 200)
        self.assertEqual((await self.client.get("me?check_channel=1")).status_code, 429)
        self.assertEqual(await channel.check(self.bot, 123), Access.ALLOWED)
        self.assertEqual(self.bot.get_chat_member.await_count, 2)

    async def test_outage_grace_does_not_slide_or_admit_unknown_users(self):
        self.bot.get_chat_member.return_value = SimpleNamespace(status="member")
        with patch.object(channel, "time", return_value=10000):
            self.assertEqual(await channel.check(self.bot, 123), Access.ALLOWED)
        self.bot.get_chat_member.side_effect = TimeoutError
        with patch.object(channel, "time", return_value=10601):
            self.assertEqual(await channel.check(self.bot, 123), Access.ALLOWED)
            self.assertEqual(await channel.check(self.bot, 123), Access.ALLOWED)
            self.assertEqual(await channel.check(self.bot, 456), Access.UNAVAILABLE)
        with patch.object(channel, "time", return_value=10901):
            self.assertEqual(await channel.check(self.bot, 123), Access.UNAVAILABLE)
        with patch.object(settings, "required_channel_enabled", False):
            self.assertEqual(await channel.check(self.bot, 456), Access.ALLOWED)
