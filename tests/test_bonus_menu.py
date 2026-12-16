"""What regular users see before and after reaching the withdrawal minimum."""

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bot.database import crud, models
from bot.handlers import referrals


class BonusMenuTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.run_sync(models.Base.metadata.create_all)
        self.enterContext(patch.object(crud, "async_session", async_sessionmaker(engine, expire_on_commit=False)))
        await crud.get_or_create_user(123)
        self.state = FSMContext(MemoryStorage(), StorageKey(bot_id=1, chat_id=123, user_id=123))
        self.user = SimpleNamespace(id=123, username="tester")
        self.edit = AsyncMock()
        self.callback = SimpleNamespace(
            from_user=self.user, message=SimpleNamespace(edit_text=self.edit),
            bot=SimpleNamespace(get_me=AsyncMock(return_value=SimpleNamespace(username="test_bot"))),
            answer=AsyncMock(),
        )

    def first_button(self):
        return self.edit.await_args.kwargs["reply_markup"].inline_keyboard[0][0]

    async def test_instructions_below_minimum_do_not_start_a_request(self):
        for increment, missing in [(0, "3 000"), (2999, "1")]:
            await crud.add_bonus_balance(123, increment)
            await referrals.show_referral(self.callback)
            self.assertIn(f"не хватает <b>{missing} б.", self.edit.await_args.args[0])
            self.assertEqual(self.first_button().text, "💡 Как вывести бонусы?")
            self.assertEqual(self.first_button().callback_data, "bonus_withdraw")
            await referrals.bonus_withdraw_start(self.callback, self.state)
            guide = self.edit.await_args.args[0]
            for phrase in ("Вывести бонусы", "номер карты", "телефон и банк", "История выводов"):
                self.assertIn(phrase, guide)
            self.assertEqual(self.first_button().callback_data, "referral")
            self.assertIsNone(await self.state.get_state())
        self.assertEqual(await crud.get_user_bonus_withdrawals(123), [])

    async def test_threshold_request_and_history(self):
        await crud.add_bonus_balance(123, 3000)
        await referrals.show_referral(self.callback)
        self.assertEqual(self.first_button().text, "💸 Вывести бонусы")
        self.assertIn("введи сумму", self.edit.await_args.args[0])
        await referrals.bonus_withdraw_start(self.callback, self.state)
        self.assertIn("Шаг 1 из 2", self.edit.await_args.args[0])
        msg = SimpleNamespace(from_user=self.user, text="3 000", answer=AsyncMock())
        await referrals.bonus_withdraw_amount(msg, self.state)
        self.assertIn("Шаг 2 из 2", msg.answer.await_args.args[0])
        self.assertEqual(await crud.get_bonus_balance(123), 3000)
        msg.text = "Тестовые реквизиты"
        with patch.object(referrals, "notify_admins", new=AsyncMock()):
            await referrals.bonus_withdraw_requisites(msg, self.state)
        self.assertEqual(await crud.get_bonus_balance(123), 0)
        self.assertIsNone(await self.state.get_state())
        await referrals.bonus_withdraw_history(self.callback)
        self.assertIn("В обработке", self.edit.await_args.args[0])
        self.assertEqual(self.first_button().callback_data, "referral")
        # A previous message can still contain the original withdrawal button.
        await referrals.bonus_withdraw_start(self.callback, self.state)
        self.assertIn("Как вывести бонусы?", self.edit.await_args.args[0])
        self.assertIsNone(await self.state.get_state())
