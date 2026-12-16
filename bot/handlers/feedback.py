"""Private, explicitly requested customer feedback."""
from datetime import datetime, timedelta

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from loguru import logger
from sqlalchemy import select

from bot.config import settings
from bot.database import crud
from bot.database.models import Feedback

router = Router()
CATEGORIES = {"like": "Что нравится", "problem": "Что не нравится", "idea": "Предложить идею"}


class Review(StatesGroup):
    text = State()


def keyboard(choices):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, callback_data="review:" + key)]
        for key, label in choices.items()
    ])


@router.message(Command("feedback"), F.chat.type == "private")
@router.callback_query(F.data == "review:menu", F.message.chat.type == "private")
async def menu(event: Message | CallbackQuery, state: FSMContext):
    if isinstance(event, CallbackQuery):
        await event.answer()
        event = event.message
    await state.clear()
    await event.answer("Что хочешь рассказать о VelTon?", reply_markup=keyboard(CATEGORIES))


@router.callback_query(F.data.startswith("review:"), F.message.chat.type == "private")
async def choose(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    key = callback.data.split(":")[1]
    if key == "cancel":
        await state.clear()
        await callback.message.answer("Отменено. Вернуться в меню — /start")
    elif key in CATEGORIES:
        await state.set_state(Review.text)
        await state.set_data({"category": key})
        await callback.message.answer(
            f"{CATEGORIES[key]}\n\nНапиши одним сообщением до 2000 символов. "
            "Команда увидит отзыв и твой Telegram ID. Не присылай ключи или пароли.",
            reply_markup=keyboard({"cancel": "Отмена"}),
        )


@router.message(Review.text, F.chat.type == "private", F.text.startswith("/"))
async def leave(message: Message, state: FSMContext):
    from aiogram.dispatcher.event.bases import SkipHandler
    await state.clear()
    raise SkipHandler


@router.message(StateFilter(Review.text), F.chat.type == "private")
async def submit(message: Message, state: FSMContext):
    text = (message.text or "").strip()
    if not 1 <= len(text) <= 2000:
        await message.answer("Нужен текст до 2000 символов. Попробуй ещё раз.")
        return
    uid = message.from_user.id
    category = (await state.get_data())["category"]
    async with crud.async_session() as db, db.begin():
        recent = await db.scalar(select(Feedback.id).where(
            Feedback.telegram_id == uid, Feedback.created_at > datetime.utcnow() - timedelta(minutes=1)
        ))
        if not recent:
            db.add(Feedback(telegram_id=uid, category=category, message=text))
    if recent:
        await message.answer("Можно отправлять один отзыв в минуту. Попробуй чуть позже.")
        return
    await state.clear()
    await message.answer("Спасибо! Отзыв сохранён для команды VelTon. Вернуться в меню — /start")
    for admin in settings.admin_ids:
        try:
            await message.bot.send_message(admin, f"Отзыв · {CATEGORIES[category]} · {uid}\n\n{text}",
                                           parse_mode=None, disable_web_page_preview=True)
        except Exception:
            logger.warning("Feedback saved but notification failed")
