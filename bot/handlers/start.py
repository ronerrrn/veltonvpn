"""VelTon VPN Bot — /start, /help handlers & main menu."""

from datetime import datetime
from html import escape

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import BotCommand, CallbackQuery, LinkPreviewOptions, Message
from loguru import logger

from bot.database import crud
from bot.keyboards.inline import main_menu_kb, about_kb
from bot.config import DEVICE_LIMIT, PLANS, get_plan_name, settings
from bot.services.trial import TRIAL_DAYS, TRIAL_GB, activate_trial

router = Router(name="start")


NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


def site_link() -> str:
    url = settings.site_domain.strip().rstrip("/") or "https://veltonvpn.win"
    return f'Наш сайт — <a href="{escape(url)}">VelTon</a>'


def welcome_text() -> str:
    return (
        "🌐 <b>С возвращением в VelTon!</b> 🤍\n\n"
        "👤 Открой <b>«Мой профиль»</b>, чтобы проверить остаток трафика, "
        "подключить ещё одно устройство или продлить подписку.\n\n"
        "🎁 В разделе <b>«Бонусы за друзей»</b> есть твоя ссылка для приглашений. "
        "Делись ей с друзьями и оплачивай подписку бонусами за их покупки.\n\n"
        "💬 Нужна помощь? Загляни в «Подробнее о нас» и напиши в поддержку. Будем рады помочь!\n\n"
        f"{site_link()}\n\n"
        "Выбери действие ниже 👇"
    )


def trial_retry_text() -> str:
    return (
        "🌐 <b>Добро пожаловать в VelTon!</b> 🤍\n\n"
        "Пока не удалось активировать пробную подписку. "
        "Нажми «Подключиться», чтобы попробовать ещё раз.\n\n"
        "💬 Если не получится, напиши в поддержку через «Подробнее о нас». Мы поможем!\n\n"
        f"{site_link()}"
    )


def trial_text(sub) -> str:
    return (
        "🌐 <b>Добро пожаловать в VelTon!</b> 🤍\n\n"
        "🎁 Твоя пробная подписка уже активна!\n"
        f"<b>{TRIAL_DAYS} дня бесплатно · {TRIAL_GB} ГБ трафика</b>\n"
        f"Доступ до {sub.expires_at:%d.%m.%Y %H:%M} UTC.\n\n"
        "⚡ <b>Быстрый, безопасный и надёжный VPN</b>\n\n"
        "✅ Поддержка VLESS, VMess и Shadowsocks\n"
        "🚀 Высокая скорость соединения\n"
        f"📦 {PLANS['1month']['traffic_gb']} ГБ в месяц на платных тарифах\n"
        f"📱 До {DEVICE_LIMIT} устройств одновременно\n"
        "🌍 Серверы в разных странах\n\n"
        "Любимые сервисы всегда под рукой 🤍\n\n"
        f"{site_link()}\n\n"
        "Нажми <b>«Подключиться»</b> — покажем, как установить Happ и добавить подписку 👇"
    )


HELP_TEXT = """
❓ <b>Помощь — VelTon</b>

📋 <b>Доступные команды:</b>

/start — Главное меню
/profile — Мой профиль
/buy — Оформить подписку
/feedback — Оставить отзыв
/promo — Активировать промокод
/help — Помощь и список команд
/paysupport — Поддержка по оплате
/howto — Инструкции по подключению
/sub — Моя подписка и покупка трафика

/yo - йоу

👨‍💻 <b>Поддержка:</b>
Если у тебя возникли вопросы или проблемы — напиши нашему менеджеру: @sidneyvpn

📢 <b>Канал:</b>
Новости и обновления: @veltonww
"""


# ── Bot commands list for Telegram menu ──────────────────────

BOT_COMMANDS = [
    BotCommand(command="start", description="🏠 Главное меню"),
    BotCommand(command="help", description="❓ Помощь и команды"),
    BotCommand(command="paysupport", description="💳 Поддержка по оплате"),
]


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    """Handle /start command."""
    if not message.from_user:
        return

    user = await register_start(message)
    text, keyboard = await start_menu(user)
    await message.answer(text, reply_markup=keyboard, parse_mode="HTML", link_preview_options=NO_PREVIEW)


async def register_start(message: Message):
    """Preserve referral attribution even when onboarding pauses for a channel join."""
    # Check for referral deep link
    referred_by = None
    if message.text and len(message.text.split()) > 1:
        ref_code = message.text.split()[1]
        if ref_code.startswith("ref_"):
            ref_code = ref_code[4:]
            referrer = await crud.get_user_by_referral(ref_code)
            if not referrer and ref_code.isdigit():
                referrer = await crud.get_user(int(ref_code))
            if referrer and referrer.telegram_id != message.from_user.id:
                referred_by = referrer.telegram_id

    # Register or update user
    user = await crud.get_or_create_user(
        telegram_id=message.from_user.id,
        username=message.from_user.username,
        first_name=message.from_user.first_name,
        last_name=message.from_user.last_name,
        language_code=message.from_user.language_code or "ru",
        referred_by=referred_by,
        eligible_for_trial=True,
    )

    # Late attribution: an existing user who never paid can still be attached
    # to the referrer when they follow the referral link for the first time.
    if referred_by and not user.referred_by:
        referrer_user = await crud.get_user(referred_by)
        # Prevent mutual (A→B→A) referral chains
        if referrer_user and referrer_user.referred_by != message.from_user.id:
            payments = await crud.get_payments(message.from_user.id)
            if not any(p.status == "paid" for p in payments):
                await crud.attach_referrer(message.from_user.id, referred_by)

    return user


async def start_menu(user):
    text, keyboard = welcome_text(), main_menu_kb()
    if user and user.pending_trial_username:
        try:
            sub = await activate_trial(user.telegram_id)
        except Exception:
            logger.exception("Could not provision trial for {}", user.telegram_id)
            text, keyboard = trial_retry_text(), main_menu_kb(newcomer=True, retry=True)
        else:
            if sub:
                text, keyboard = trial_text(sub), main_menu_kb(newcomer=True)

    return text, keyboard


@router.callback_query(F.data.in_({"back_welcome", "retry_trial"}))
async def welcome_menu(callback: CallbackQuery) -> None:
    telegram_id = callback.from_user.id
    user = await crud.get_user(telegram_id)
    if callback.data == "retry_trial" and user and user.pending_trial_username:
        try:
            await activate_trial(telegram_id)
        except Exception:
            logger.exception("Trial retry failed for {}", telegram_id)
            await callback.answer("Не удалось подключиться. Попробуй позже.", show_alert=True)
            return
        user = await crud.get_user(telegram_id)

    sub = await crud.get_active_subscription(telegram_id)
    if sub and sub.plan_key == "trial" and sub.expires_at and sub.expires_at > datetime.utcnow():
        text, keyboard = trial_text(sub), main_menu_kb(newcomer=True)
    elif user and user.pending_trial_username:
        text, keyboard = trial_retry_text(), main_menu_kb(newcomer=True, retry=True)
    else:
        text, keyboard = welcome_text(), main_menu_kb()
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML", link_preview_options=NO_PREVIEW)
    await callback.answer()


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    """Handle /help command."""
    await message.answer(HELP_TEXT, reply_markup=main_menu_kb(), parse_mode="HTML")


@router.message(Command("paysupport"))
async def cmd_paysupport(message: Message) -> None:
    """Handle /paysupport — required by Telegram for bots accepting Stars."""
    if not message.from_user:
        return

    manager = settings.support_chat_url.rstrip("/").rsplit("/", 1)[-1].strip()
    if manager:
        support_line = f"напиши нашему менеджеру @{manager}."
        support_footer = f"Поддержка: @{manager}"
    else:
        support_line = "напиши в поддержку через меню «Подробнее о нас»."
        support_footer = "Поддержка: меню «Подробнее о нас»"

    text = (
        "💳 <b>Поддержка по оплате</b>\n\n"
        f"Если платёж не прошёл, списался дважды или нужен возврат — {support_line}\n\n"
        "В обращении укажи:\n"
        "• Дату и сумму платежа\n"
        "• Тариф и способ оплаты (Telegram Stars / CryptoBot)\n\n"
        "<b>Возврат по правилам сервиса:</b>\n"
        "• Запрос принимается в течение 24 часов с момента первой оплаты, "
        "если сервис объективно не работает и поддержка не смогла решить проблему.\n"
        "• Заявка рассматривается до 3 рабочих дней.\n"
        "• Оплата Stars возвращается на тот же аккаунт Telegram.\n\n"
        f"{support_footer}"
    )
    await message.answer(text, reply_markup=main_menu_kb(), parse_mode="HTML")


@router.message(Command("buy"))
async def cmd_buy(message: Message) -> None:
    """Shortcut for buy."""
    from bot.keyboards.inline import plans_kb
    text = (
        "🛒 <b>Выбери тариф VelTon</b>\n\n"
        "Каждый тариф включает:\n"
        "• 500 GB трафика в месяц\n"
        "• VLESS + VMess + Shadowsocks\n"
        f"• До {DEVICE_LIMIT} устройств\n"
        "• Поддержка 24/7\n"
    )
    await message.answer(text, reply_markup=plans_kb("buy"), parse_mode="HTML")


@router.message(Command("sub"))
async def cmd_sub(message: Message) -> None:
    """Shortcut for subscription info."""
    if not message.from_user:
        return
    from bot.keyboards.inline import subscription_kb
    from bot.services.marzban import marzban
    from bot.utils.helpers import format_bytes, format_remaining_time, resolve_subscription_url

    sub = await crud.get_active_subscription(message.from_user.id, include_limited=True)
    if not sub:
        await message.answer(
            "📊 <b>У тебя нет активной подписки</b>\n\nОткрой «Мой профиль» и выбери тариф.",
            reply_markup=main_menu_kb(), parse_mode="HTML",
        )
        return

    live_status = sub.status
    live_expires = sub.expires_at
    try:
        from bot.services.subscription_lookup import sync_sub_from_marzban_data

        usage = await marzban.get_user_usage(sub.marzban_username)
        used = format_bytes(usage.get("used_traffic", 0))
        limit = format_bytes(usage.get("data_limit", 0))
        remaining = format_bytes(usage.get("remaining", 0))
        live_status, live_expires = await sync_sub_from_marzban_data(sub, usage)
    except Exception:
        used = limit = remaining = "—"

    status_emoji = "🟢" if live_status == "active" else "🔴"
    plan = PLANS.get(sub.plan_key, {})
    time_left = format_remaining_time(live_expires)
    sub_url = await resolve_subscription_url(sub)

    text = (
        f"📊 <b>Моя подписка VelTon</b>\n\n"
        f"{status_emoji} Статус: <b>{live_status}</b>\n"
        f"{plan.get('emoji', '🔘')} Тариф: <b>{get_plan_name(sub.plan_key)}</b>\n"
        f"📅 До: <b>{live_expires.strftime('%d.%m.%Y %H:%M') if live_expires else '—'}</b>\n"
        f"⏳ Осталось: <b>{time_left}</b>\n\n"
        f"📊 <b>Трафик:</b>\n"
        f"   Использовано: {used}\n"
        f"   Лимит: {limit}\n"
        f"   Осталось: {remaining}\n\n"
        f"🔗 Ссылка подписки:\n"
        f"<code>{sub_url}</code>"
    )
    can_top_up = live_status in {"active", "limited"} and bool(sub.traffic_limit_bytes)
    await message.answer(text, reply_markup=subscription_kb(sub_url or "", can_top_up=can_top_up), parse_mode="HTML")


@router.message(Command("profile"))
async def cmd_profile(message: Message) -> None:
    """Shortcut for profile."""
    if not message.from_user:
        return
    from bot.keyboards.inline import back_kb

    user = await crud.get_user(message.from_user.id)
    subs = await crud.get_subscriptions(message.from_user.id)
    payments = await crud.get_payments(message.from_user.id)
    referrals = await crud.count_referrals(message.from_user.id)
    rewarded_referrals = await crud.count_rewarded_referrals(message.from_user.id)
    bonus_balance = await crud.get_bonus_balance(message.from_user.id)

    active_sub = next((s for s in subs if s.status == "active"), None)
    paid_payments = [p for p in payments if p.status == "paid"]

    text = (
        f"👤 <b>Твой профиль</b>\n\n"
        f"🆔 ID: <code>{message.from_user.id}</code>\n"
        f"👤 Имя: {message.from_user.full_name}\n"
        f"📅 Зарегистрирован: {user.created_at.strftime('%d.%m.%Y') if user else '—'}\n\n"
        f"📊 Подписка: {'✅ Активна' if active_sub else '❌ Нет'}\n"
        f"💰 Платежей: {len(paid_payments)}\n"
        f"👥 Рефералов: {referrals} (оплатили: {rewarded_referrals})\n"
        f"🎁 Бонусный баланс: {bonus_balance} б. (1 б. = 1 ₽)\n"
        f"🔗 Реф. код: <code>{user.referral_code if user else '—'}</code>"
    )
    await message.answer(text, reply_markup=back_kb(), parse_mode="HTML")


@router.message(Command("howto"))
async def cmd_howto(message: Message) -> None:
    """Shortcut for how-to."""
    from bot.keyboards.inline import howto_kb
    await message.answer(
        "📱 <b>Как подключить VelTon?</b>\n\nВыбери свою платформу 👇",
        reply_markup=howto_kb(), parse_mode="HTML",
    )
@router.message(Command("yo"))
async def cmd_yo(message: Message) -> None:
    await message.answer(
        "йоу 🤙"
    )
@router.message(Command("velton"))
async def cmd_velton(message: Message) -> None:
    await message.answer(
        "привет"
    )

@router.callback_query(F.data == "back_main")
async def back_to_main(callback: CallbackQuery) -> None:
    """Return to main menu."""
    await callback.message.edit_text(  # type: ignore[union-attr]
        welcome_text(),
        reply_markup=main_menu_kb(),
        parse_mode="HTML",
        link_preview_options=NO_PREVIEW,
    )
    await callback.answer()




@router.callback_query(F.data.in_({"about", "about_welcome"}))
async def show_about_menu(callback: CallbackQuery) -> None:
    text = (
        "ℹ️ <b>О сервисе VelTon</b>\n\n"
        "Высокоскоростной и надёжный сервис для безопасной работы в сети 💯\n\n"
        "Выбери нужный документ ниже, чтобы прочитать его 👇"
    )
    await callback.message.edit_text(  # type: ignore[union-attr]
        text,
        reply_markup=about_kb(newcomer=callback.data == "about_welcome"),
        parse_mode="HTML",
    )
    await callback.answer()


