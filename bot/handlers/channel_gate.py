"""Require channel membership for user actions, including administrator actions."""
from aiogram import BaseMiddleware, Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import (
    CallbackQuery, ChatMemberUpdated, InlineKeyboardButton, InlineKeyboardMarkup,
    Message, PreCheckoutQuery,
)

from bot.config import settings
from bot.database import crud
from bot.handlers import feedback, start, subscription
from bot.services import channel
from bot.services.channel import Access

router = Router(name="channel_gate")


def join_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Подписаться на канал", url=settings.join_url)],
        [InlineKeyboardButton(text="✅ Проверить подписку", callback_data="channel:check")],
        [InlineKeyboardButton(text="💬 Поддержка", url=settings.support_chat_url)],
    ])


async def resume(bot: Bot, uid: int):
    prompt_id = await channel.take_prompt(uid)
    if not prompt_id:
        return
    user = await crud.get_user(uid)
    if user:
        text, keyboard = await start.start_menu(user)
    else:
        text, keyboard = "Подписка подтверждена! Нажми /start, чтобы начать.", None
    options = dict(chat_id=uid, text=text, reply_markup=keyboard,
                   parse_mode="HTML", link_preview_options=start.NO_PREVIEW)
    try:
        try:
            await bot.edit_message_text(message_id=prompt_id, **options)
        except TelegramBadRequest:
            await bot.send_message(**options)
    except TelegramForbiddenError:
        # The user may have blocked the bot while the prompt was pending.
        return


# Deliver settled Stars payments before stateful input handlers (e.g. feedback).
router.message.register(subscription.process_stars_payment, F.successful_payment)


@router.chat_member()
async def membership_changed(event: ChatMemberUpdated, bot: Bot):
    if event.chat.type != "channel" or (event.chat.username or "").lower() != settings.channel_handle:
        return
    member = event.new_chat_member
    uid = member.user.id
    joined = channel.is_member(member)
    changed = await channel.record_event(uid, joined, event.date.timestamp())
    if changed and joined:
        await resume(bot, uid)


@router.callback_query(F.data == "channel:check")
async def verify(callback: CallbackQuery, bot: Bot):
    uid = callback.from_user.id
    result = await channel.check(bot, uid, force=True)
    if result != Access.ALLOWED:
        await callback.answer(result.value, show_alert=True)
        return
    await callback.answer("Подписка подтверждена!")
    await resume(bot, uid)


class ChannelGate(BaseMiddleware):
    async def __call__(self, handler, event, data):
        target = data["handler"].callback
        if target in (verify, feedback.leave, start.cmd_paysupport, subscription.process_stars_payment,
                      subscription.check_crypto_payment, subscription.check_rub_payment):
            return await handler(event, data)
        if not event.from_user:
            return
        uid = event.from_user.id
        bot = data["bot"]
        result = await channel.check(bot, uid)
        if result == Access.ALLOWED:
            if target is start.cmd_start:
                # A fresh /start supersedes a prompt left by a missed join update.
                await channel.take_prompt(uid)
            return await handler(event, data)
        if isinstance(event, PreCheckoutQuery):
            return await event.answer(ok=False, error_message=result.value)
        if isinstance(event, CallbackQuery):
            await event.answer()
        msg = event if isinstance(event, Message) else event.message
        if not msg or msg.chat.type != "private" or msg.chat.id != uid:
            return
        if target is start.cmd_start:
            await start.register_start(msg)
        prompt = await bot.send_message(
            uid, "👋 <b>Добро пожаловать в VelTon!</b>\n\n"
            "В нашем канале публикуем новости сервиса и промокоды.\n\n" + result.value,
            reply_markup=join_keyboard(), parse_mode="HTML",
        )
        # The user might have joined while Telegram was sending the prompt.
        if await channel.remember_prompt(uid, prompt.message_id):
            await resume(bot, uid)
