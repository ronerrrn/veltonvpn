"""VelTon VPN Bot — /start, /help handlers & main menu."""

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import BotCommand, CallbackQuery, Message
from loguru import logger

from bot.database import crud
from bot.keyboards.inline import main_menu_kb, about_kb
from bot.config import settings

router = Router(name="start")


WELCOME_TEXT = """
🌐 <b>Добро пожаловать в VelTon🤍</b>

⚡ <b>Быстрый, безопасный, надёжный </b>

✅ Поддержка VLESS, VMess, Shadowsocks
🚀 Высокая скорость соединения
📦 500 GB трафика в месяц
📱 До 3 устройств одновременно
🌍 Серверы в разных странах 🤍

Любимые сервисы всегда под рукой.

Наш сайт - <a href="https://veltonvpn.win">Velton</a>

Выбери действие ниже 👇
"""

HELP_TEXT = """
❓ <b>Помощь — VelTon</b>

📋 <b>Доступные команды:</b>
/start — Главное меню
/help — Помощь и список команд
/buy — Оформить подписку
/sub — Моя подписка
/profile — Мой профиль
/promo — Активировать промокод
/paysupport — Поддержка по оплате

👨‍💻 <b>Поддержка:</b>
Если у тебя возникли вопросы или проблемы — напиши нашему менеджеру: @sidneyvpn

📢 <b>Канал:</b>
Новости и обновления: @veltonww
"""


# ── Bot commands list for Telegram menu ──────────────────────

BOT_COMMANDS = [
    BotCommand(command="start", description="🏠 Главное меню"),
    BotCommand(command="help", description="❓ Помощь и команды"),
    BotCommand(command="buy", description="🛒 Купить"),
    BotCommand(command="sub", description="📊 Моя подписка"),
    BotCommand(command="profile", description="👤 Мой профиль"),
    BotCommand(command="promo", description="🎟 Активировать промокод"),
    #BotCommand(command="howto", description="📱 Инструкция подключения"),
    BotCommand(command="paysupport", description="💳 Поддержка по оплате"),
    BotCommand(command="admin", description="🔧 Админ-панель"),
]


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    """Handle /start command."""
    if not message.from_user:
        return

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

    # Determine whether this is the user's first contact with the bot
    was_new = await crud.get_user(message.from_user.id) is None

    # Register or update user
    user = await crud.get_or_create_user(
        telegram_id=message.from_user.id,
        username=message.from_user.username,
        first_name=message.from_user.first_name,
        last_name=message.from_user.last_name,
        language_code=message.from_user.language_code or "ru",
        referred_by=referred_by,
    )

    # Late attribution: an existing user who never paid can still be attached
    # to the referrer when they follow the referral link for the first time.
    if referred_by and not was_new and not user.referred_by:
        referrer_user = await crud.get_user(referred_by)
        # Prevent mutual (A→B→A) referral chains
        if referrer_user and referrer_user.referred_by != message.from_user.id:
            payments = await crud.get_payments(message.from_user.id)
            if not any(p.status == "paid" for p in payments):
                await crud.attach_referrer(message.from_user.id, referred_by)

    text = WELCOME_TEXT

    # First /start — hand out a personal 3-day trial promo code
    if was_new:
        try:
            promo = await crud.create_trial_promo_code(message.from_user.id, days=3)
            text += (
                "\n🎁 <b>Подарок за первый запуск!</b>\n\n"
                "Твой персональный промокод на <b>3 дня</b> бесплатно:\n"
                f"<code>{promo.code}</code>\n\n"
                "Он действует только для тебя и только один раз.\n"
                "Активируй его через «🎟 Промокод» или команду /promo 👇"
            )
        except Exception as exc:  # never block registration on promo errors
            logger.error(f"Trial promo creation failed for {message.from_user.id}: {exc}")

    await message.answer(text, reply_markup=main_menu_kb(), parse_mode="HTML")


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
        support_line = "напиши в поддержку через меню «О сервисе»."
        support_footer = "Поддержка: меню «О сервисе»"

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
        "• До 3 устройств\n"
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
    from bot.config import PLANS

    sub = await crud.get_active_subscription(message.from_user.id)
    if not sub:
        await message.answer(
            "📊 <b>У тебя нет активной подписки</b>\n\nНажми «🛒 Купить» чтобы начать!",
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
        f"{plan.get('emoji', '🔘')} Тариф: <b>{plan.get('name', sub.plan_key)}</b>\n"
        f"📅 До: <b>{live_expires.strftime('%d.%m.%Y %H:%M') if live_expires else '—'}</b>\n"
        f"⏳ Осталось: <b>{time_left}</b>\n\n"
        f"📊 <b>Трафик:</b>\n"
        f"   Использовано: {used}\n"
        f"   Лимит: {limit}\n"
        f"   Осталось: {remaining}\n\n"
        f"🔗 Ссылка подписки:\n"
        f"<code>{sub_url}</code>"
    )
    await message.answer(text, reply_markup=subscription_kb(sub_url or ""), parse_mode="HTML")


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


@router.callback_query(F.data == "back_main")
async def back_to_main(callback: CallbackQuery) -> None:
    """Return to main menu."""
    await callback.message.edit_text(  # type: ignore[union-attr]
        WELCOME_TEXT,
        reply_markup=main_menu_kb(),
        parse_mode="HTML",
    )
    await callback.answer()




# 2. Реакция бота на нажатие кнопки "ℹ️ О VelTon"
@router.callback_query(F.data == "about")
async def show_about_menu(callback: CallbackQuery) -> None:
    text = (
        "ℹ️ <b>О сервисе VelTon</b>\n\n"
        "Высокоскоростной и надёжный сервис для безопасной работы в сети 💯\n\n"
        "Выбери нужный документ ниже, чтобы прочитать его 👇"
    )
    await callback.message.edit_text(  # type: ignore[union-attr]
        text,
        reply_markup=about_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


