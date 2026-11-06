"""VelTon VPN Bot — /start, /help handlers & main menu."""

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import BotCommand, CallbackQuery, Message

from bot.database import crud
from bot.keyboards.inline import main_menu_kb
from bot.config import settings

router = Router(name="start")


WELCOME_TEXT = """
🌐 <b>Добро пожаловать в VelTon VPN!</b>

⚡ <b>Быстрый, безопасный, надёжный VPN</b>

✅ Поддержка VLESS, VMess, Shadowsocks
✅ Серверы с высокой скоростью
✅ 500 GB трафика в месяц
✅ До 3 устройств одновременно
✅ Рекомендуемый клиент — Happ

Выбери действие ниже 👇
"""

HELP_TEXT = """
❓ <b>Помощь — VelTon VPN</b>

📋 <b>Доступные команды:</b>
/start — Главное меню
/help — Помощь и список команд
/buy — Купить подписку VPN
/sub — Моя подписка
/profile — Мой профиль
/promo — Активировать промокод
/howto — Инструкция по подключению

👨‍💻 <b>Поддержка:</b>
Если у тебя возникли вопросы или проблемы — напиши нашему менеджеру: @geupx

📢 <b>Канал:</b>
Новости и обновления: @VelTonVPN
"""


# ── Bot commands list for Telegram menu ──────────────────────

BOT_COMMANDS = [
    BotCommand(command="start", description="🏠 Главное меню"),
    BotCommand(command="help", description="❓ Помощь и команды"),
    BotCommand(command="buy", description="🛒 Купить VPN"),
    BotCommand(command="sub", description="📊 Моя подписка"),
    BotCommand(command="profile", description="👤 Мой профиль"),
    BotCommand(command="promo", description="🎟 Активировать промокод"),
    BotCommand(command="howto", description="📱 Инструкция подключения"),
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
            if referrer and referrer.telegram_id != message.from_user.id:
                referred_by = referrer.telegram_id

    # Register or update user
    await crud.get_or_create_user(
        telegram_id=message.from_user.id,
        username=message.from_user.username,
        first_name=message.from_user.first_name,
        last_name=message.from_user.last_name,
        language_code=message.from_user.language_code or "ru",
        referred_by=referred_by,
    )

    await message.answer(WELCOME_TEXT, reply_markup=main_menu_kb(), parse_mode="HTML")


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    """Handle /help command."""
    await message.answer(HELP_TEXT, reply_markup=main_menu_kb(), parse_mode="HTML")


@router.message(Command("buy"))
async def cmd_buy(message: Message) -> None:
    """Shortcut for buy."""
    from bot.keyboards.inline import plans_kb
    text = (
        "🛒 <b>Выбери тариф VelTon VPN</b>\n\n"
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
    from bot.utils.helpers import format_bytes, format_remaining_time
    from bot.config import PLANS

    sub = await crud.get_active_subscription(message.from_user.id)
    if not sub:
        await message.answer(
            "📊 <b>У тебя нет активной подписки</b>\n\nНажми «🛒 Купить VPN» чтобы начать!",
            reply_markup=main_menu_kb(), parse_mode="HTML",
        )
        return

    try:
        usage = await marzban.get_user_usage(sub.marzban_username)
        used = format_bytes(usage.get("used_traffic", 0))
        limit = format_bytes(usage.get("data_limit", 0))
        remaining = format_bytes(usage.get("remaining", 0))
        status_emoji = "🟢" if usage.get("status") == "active" else "🔴"
    except Exception:
        used = limit = remaining = "—"
        status_emoji = "⚪"

    from bot.utils.helpers import format_bytes, format_remaining_time, format_subscription_url

    status_emoji = "🟢" if sub.status == "active" else "🔴"
    plan = PLANS.get(sub.plan_key, {})
    time_left = format_remaining_time(sub.expires_at)
    sub_url = format_subscription_url(sub.subscription_url)

    text = (
        f"📊 <b>Моя подписка VelTon VPN</b>\n\n"
        f"{status_emoji} Статус: <b>{sub.status}</b>\n"
        f"{plan.get('emoji', '🔘')} Тариф: <b>{plan.get('name', sub.plan_key)}</b>\n"
        f"📅 До: <b>{sub.expires_at.strftime('%d.%m.%Y %H:%M') if sub.expires_at else '—'}</b>\n"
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

    active_sub = next((s for s in subs if s.status == "active"), None)
    paid_payments = [p for p in payments if p.status == "paid"]

    text = (
        f"👤 <b>Твой профиль</b>\n\n"
        f"🆔 ID: <code>{message.from_user.id}</code>\n"
        f"👤 Имя: {message.from_user.full_name}\n"
        f"📅 Зарегистрирован: {user.created_at.strftime('%d.%m.%Y') if user else '—'}\n\n"
        f"📊 Подписка: {'✅ Активна' if active_sub else '❌ Нет'}\n"
        f"💰 Платежей: {len(paid_payments)}\n"
        f"👥 Рефералов: {referrals}\n"
        f"🔗 Реф. код: <code>{user.referral_code if user else '—'}</code>"
    )
    await message.answer(text, reply_markup=back_kb(), parse_mode="HTML")


@router.message(Command("howto"))
async def cmd_howto(message: Message) -> None:
    """Shortcut for how-to."""
    from bot.keyboards.inline import howto_kb
    await message.answer(
        "📱 <b>Как подключить VelTon VPN?</b>\n\nВыбери свою платформу 👇",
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
