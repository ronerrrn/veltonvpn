"""First contact, trial retries and the Telegram menu, with no live accounts."""

import asyncio
from datetime import datetime
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from aiogram.types import Message
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bot.config import settings
from bot.database import _apply_light_migrations, crud, models
from bot.handlers import admin, start, subscription
from bot.services import fulfillment, trial
from bot.services.activation import activate_subscription
from web.routes import mini_profile as miniapp


def message(text="/start"):
    return SimpleNamespace(
        text=text, from_user=SimpleNamespace(
            id=123, username="tester", first_name="Тест", last_name=None, language_code="ru",
        ),
        answer=AsyncMock(),
    )


def buttons(answer):
    return [button for row in answer.await_args.kwargs["reply_markup"].inline_keyboard for button in row]


class OnboardingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        engine = create_async_engine(f"sqlite+aiosqlite:///{folder}/test.db")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.run_sync(models.Base.metadata.create_all)
        self.enterContext(patch.object(crud, "async_session", async_sessionmaker(engine, expire_on_commit=False)))
        self.enterContext(patch.object(settings, "site_domain", "https://test.example"))
        self.enterContext(patch.object(settings, "use_site_subscription", True))
        self.panel = self.enterContext(patch.object(trial, "marzban", AsyncMock()))
        self.remote = {
            "expire": int(time.time()) + 3 * 86400, "subscription_url": "https://test.example/sub/token",
            "data_limit": 50 * 1024**3, "status": "active",
        }
        self.panel.create_user.return_value = self.remote
        self.panel.get_user.return_value = None
        self.enterContext(patch.object(miniapp, "get_bot_username", AsyncMock(return_value="test_bot")))
        self.enterContext(patch.object(miniapp, "marzban", self.panel))

    def assert_site_link(self, answer):
        self.assertIn('<a href="https://test.example">VelTon</a>', answer.await_args.args[0])
        self.assertTrue(answer.await_args.kwargs["link_preview_options"].is_disabled)

    async def test_first_start_then_returning_user(self):
        referrer = await crud.get_or_create_user(456)
        msg = message(f"/start ref_{referrer.referral_code}")
        await start.cmd_start(msg)
        new = buttons(msg.answer)
        self.assertEqual([b.text for b in new], ["🚀 Подключиться", "ℹ️ Подробнее о нас"])
        self.assert_site_link(msg.answer)
        self.assertIn("50 ГБ трафика", msg.answer.await_args.args[0])
        self.assertIn("500 ГБ в месяц на платных тарифах", msg.answer.await_args.args[0])
        self.assertEqual(new[0].web_app.url, "https://test.example/app?tab=connect")
        self.assertIn("3 дня", msg.answer.await_args.args[0])
        self.assertNotIn("промокод", msg.answer.await_args.args[0].lower())
        self.assertIsNone(await crud.get_personal_promo(123))
        self.assertEqual(await crud.get_payments(123), [])
        user = await crud.get_user(123)
        self.assertEqual(user.referred_by, 456)
        self.assertEqual(await crud.get_bonus_balance(456), 0)
        self.assertIsNone(user.pending_trial_username)
        params = self.panel.create_user.await_args.kwargs
        self.assertEqual((params["days"], params["traffic_bytes"]), (3, 50 * 1024**3))
        sub = await crud.get_active_subscription(123)
        self.assertEqual(sub.plan_key, "trial")
        self.assertEqual(sub.marzban_username, params["username"])
        self.assertGreater((sub.expires_at - datetime.utcnow()).total_seconds(), 3 * 86400 - 60)
        profile = await miniapp.get_miniapp_profile({"id": 123})
        self.assertEqual(profile["subscription"]["daysLeft"], 3)
        self.assertEqual(profile["subscription"]["planName"], "Пробный")
        self.assertEqual(profile["subscription"]["subUrl"], self.remote["subscription_url"])

        callback = SimpleNamespace(
            from_user=msg.from_user, message=SimpleNamespace(edit_text=AsyncMock()),
            data=new[1].callback_data, answer=AsyncMock(),
        )
        await start.show_about_menu(callback)
        callback.data = buttons(callback.message.edit_text)[-1].callback_data
        self.assertEqual(callback.data, "back_welcome")
        await start.welcome_menu(callback)
        self.assertEqual(len(buttons(callback.message.edit_text)), 2)
        self.assert_site_link(callback.message.edit_text)

        await start.cmd_start(msg)
        regular = buttons(msg.answer)
        self.assertEqual([b.text for b in regular], ["👤 Мой профиль", "🎁 Бонусы за друзей", "ℹ️ Подробнее о нас"])
        self.assert_site_link(msg.answer)
        await start.back_to_main(callback)
        self.assert_site_link(callback.message.edit_text)
        self.assertEqual(regular[0].web_app.url, "https://test.example/app")
        self.assertEqual([b.callback_data for b in regular[1:]], ["referral", "about"])
        await crud.delete_subscription(sub.id)
        await start.cmd_start(msg)
        self.panel.create_user.assert_awaited_once()

    async def test_parallel_start_issues_one_subscription(self):
        await asyncio.gather(start.cmd_start(message()), start.cmd_start(message()))
        self.panel.create_user.assert_awaited_once()
        self.assertEqual(len(await crud.get_subscriptions(123)), 1)

    async def test_purchase_extends_trial_instead_of_replacing_its_key(self):
        await start.cmd_start(message())
        original = await crud.get_active_subscription(123)
        payment = await crud.create_payment(123, "1month", "stars", 115, "XTR")
        await crud.claim_payment_for_activation(payment.id, charge_id="test")
        self.panel.get_user.return_value = self.remote
        self.panel.get_subscription_url.return_value = original.subscription_url
        with patch.object(fulfillment, "marzban", self.panel):
            await activate_subscription(123, "1month", payment_id=payment.id)
        renewed = await crud.get_active_subscription(123)
        self.assertEqual((renewed.id, renewed.plan_key), (original.id, "1month"))
        self.assertEqual(renewed.subscription_url, original.subscription_url)
        self.assertEqual((renewed.expires_at - original.expires_at).days, 30)
        self.assertEqual(renewed.traffic_limit_bytes, 550 * 1024**3)
        self.panel.create_user.assert_awaited_once()

    async def test_retry_after_interrupted_first_start(self):
        self.panel.create_user.side_effect = TimeoutError
        msg = message()
        with patch.object(start, "logger"):
            await start.cmd_start(msg)
        self.assertEqual(buttons(msg.answer)[0].callback_data, "retry_trial")
        self.assertEqual(buttons(msg.answer)[0].text, "🚀 Подключиться")
        self.assert_site_link(msg.answer)
        self.assertIsNone(await crud.get_active_subscription(123))
        original = self.panel.create_user.await_args.kwargs
        self.assertEqual((await crud.get_user(123)).pending_trial_username, original["username"])

        self.panel.get_user.return_value = dict(self.remote, note=original["note"])
        callback = SimpleNamespace(
            from_user=msg.from_user, message=SimpleNamespace(edit_text=AsyncMock()),
            data="retry_trial", answer=AsyncMock(),
        )
        await start.welcome_menu(callback)
        self.assertEqual(self.panel.create_user.await_args.kwargs, original)
        self.assertEqual((await crud.get_active_subscription(123)).marzban_username, original["username"])
        self.assertIn("tab=connect", buttons(callback.message.edit_text)[0].web_app.url)
        await start.cmd_start(msg)
        self.assertEqual(len(await crud.get_subscriptions(123)), 1)

    async def test_legacy_user_keeps_original_promo_only(self):
        await crud.get_or_create_user(123)
        code = await crud.create_trial_promo_code(123)
        msg = message()
        await start.cmd_start(msg)
        self.assertEqual(len(buttons(msg.answer)), 3)
        self.assertTrue((await crud.get_promo_code(code.code)).is_valid)
        self.panel.create_user.assert_not_awaited()

    async def test_miniapp_before_first_start(self):
        await miniapp.get_miniapp_profile({"id": 123})
        self.assertIsNone(await crud.get_active_subscription(123))
        await start.cmd_start(message())
        self.assertEqual((await crud.get_active_subscription(123)).plan_key, "trial")

    async def test_existing_subscription_excludes_trial(self):
        await miniapp.get_miniapp_profile({"id": 123})
        await crud.create_subscription(123, "existing", "1month", "https://test.example/sub/paid", 100, None)
        await start.cmd_start(message())
        self.panel.create_user.assert_not_awaited()
        self.assertIsNone((await crud.get_user(123)).pending_trial_username)
        self.assertEqual((await crud.get_active_subscription(123)).plan_key, "1month")

    async def test_old_schema_does_not_opt_in_existing_accounts(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.exec_driver_sql("CREATE TABLE users (id INTEGER PRIMARY KEY, referred_by BIGINT)")
            await conn.exec_driver_sql("INSERT INTO users (id) VALUES (123)")
            await conn.run_sync(_apply_light_migrations)
            await conn.run_sync(_apply_light_migrations)
            result = await conn.exec_driver_sql("SELECT pending_trial_username FROM users WHERE id=123")
            self.assertIsNone(result.one()[0])

    def test_compact_commands(self):
        self.assertEqual([c.command for c in start.BOT_COMMANDS], ["start", "help", "paysupport"])

    async def test_manual_commands_are_still_routed(self):
        state = AsyncMock()
        for module, command in [
            (start, "help"), (start, "paysupport"), (start, "buy"),
            (start, "sub"), (start, "profile"), (start, "howto"),
            (subscription, "promo"), (admin, "admin"), (admin, "bonus"),
        ]:
            msg = Message.model_validate({
                "message_id": 1, "date": int(time.time()), "text": "/" + command,
                "chat": {"id": 123, "type": "private"},
                "from": {"id": 123, "first_name": "Test", "is_bot": False},
            })
            with (
                self.subTest(command=command),
                patch.object(Message, "answer", new=AsyncMock()) as answer,
                patch.object(admin, "is_admin", return_value=True),
            ):
                await module.router.propagate_event("message", msg, bot=AsyncMock(), state=state)
                answer.assert_awaited_once()
        state.set_state.assert_awaited_once_with(subscription.PromoState.waiting_code)
