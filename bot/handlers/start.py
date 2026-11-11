"""VelTon VPN Bot — /start, /help handlers & main menu."""

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import BotCommand, CallbackQuery, Message

from bot.database import crud
from bot.keyboards.inline import main_menu_kb, about_kb, back_to_about_kb
from bot.config import settings

router = Router(name="start")


WELCOME_TEXT = """
🌐 <b>Добро пожаловать в VelTon</b>

⚡ <b>Быстрый, безопасный, надёжный </b>

✅ Поддержка VLESS, VMess, Shadowsocks
✅ Серверы с высокой скоростью
✅ 500 GB трафика в месяц
✅ До 3 устройств одновременно
✅ Рекомендуемый клиент — Happ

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
/howto — Инструкция по подключению

👨‍💻 <b>Поддержка:</b>
Если у тебя возникли вопросы или проблемы — напиши нашему менеджеру: @geupx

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
    from bot.utils.helpers import format_bytes, format_remaining_time
    from bot.config import PLANS

    sub = await crud.get_active_subscription(message.from_user.id)
    if not sub:
        await message.answer(
            "📊 <b>У тебя нет активной подписки</b>\n\nНажми «🛒 Купить» чтобы начать!",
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
        f"📊 <b>Моя подписка VelTon</b>\n\n"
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

# 1. Сами тексты документов, которые бот будет показывать
LEGAL_TEXTS = {
    "privacy": (
        "🔒 <b>Политика конфиденциальности</b>\n\n"
        "Настоящая Политика регламентирует порядок обработки и защиты данных пользователей сервиса VelTon.\n\n"
        "<b>1. Собираемые данные</b>\n"
        "1.1. Сервис обрабатывает минимально необходимый объем данных для обеспечения авторизации и оплаты:\n"
        "- Идентификатор пользователя Telegram (Telegram ID);\n"
        "- Статус и срок действия подписки;\n"
        "- Системный идентификатор платежа.\n"
        "1.2. Сервис не собирает, не анализирует и не хранит данные о содержимом пользовательского трафика, "
        "посещенных сайтах или передаваемых материалах.\n\n"
        "<b>2. Цели обработки</b>\n"
        "2.1. Данные используются исключительно для:\n"
        "- Создания и активации персонального профиля доступа;\n"
        "- Учета длительности подписки;\n"
        "- Оказания технической поддержки.\n\n"
        "<b>3. Передача третьим лицам</b>\n"
        "3.1. Персональные данные Пользователя не продаются и не передаются сторонним организациям, "
        "за исключением случаев обработки транзакций платежными операторами в рамках закона.\n\n"
        "<b>4. Безопасность</b>\n"
        "4.1. Сервис принимает необходимые организационные и технические меры для защиты учетных записей "
        "от несанкционированного доступа."
    ),
    "terms": (
        "📄 <b>Пользовательское соглашение (Публичная оферта)</b>\n\n"
        "Настоящее Соглашение определяет условия использования цифрового сервиса VelTon и сопутствующих программных решений.\n\n"
        "<b>1. Предмет соглашения</b>\n"
        "1.1. Исполнитель предоставляет Пользователю доступ к персональным сетевым шлюзам, программному обеспечению "
        "и серверной инфраструктуре VelTon на условиях выбранного тарифного плана.\n"
        "1.2. Оформляя подписку, Пользователь подтверждает полное согласие с условиями настоящего Соглашения.\n\n"
        "<b>2. Условия предоставления доступа</b>\n"
        "2.1. Доступ к инфраструктуре предоставляется в автоматическом режиме после подтверждения оплаты.\n"
        "2.2. Пользователю направляется персональная конфигурация (ключ доступа) для взаимодействия с серверами сервиса.\n"
        "2.3. Срок действия доступа определяется длительностью оплаченного тарифа (периода подписки).\n\n"
        "<b>3. Права и обязанности сторон</b>\n"
        "3.1. Пользователь обязуется использовать предоставленный доступ исключительно в законных целях "
        "и не нарушать применимое законодательство.\n"
        "3.2. Запрещается использование инфраструктуры для рассылки спама, проведения сетевых атак, "
        "несанкционированного доступа к сторонним ресурсам и иных противоправных действий.\n"
        "3.3. Исполнитель имеет право приостановить доступ без компенсации при выявлении злоупотреблений "
        "и нарушений сетевой этики.\n\n"
        "<b>4. Стоимость и порядок расчетов</b>\n"
        "4.1. Стоимость подписки указывается в интерфейсе бота или на странице оформления заказа.\n"
        "4.2. Все расчеты производятся в безналичном порядке через подключенные платежные шлюзы.\n\n"
        "<b>5. Контакты и поддержка</b>\n"
        "По всем вопросам работы сервиса обращаться в службу технической поддержки: @VelTonVPN_bot."
    ),
    "pd": (
        "💳 <b>Правила возврата денежных средств</b>\n\n"
        "Настоящие Правила определяют порядок возврата оплаты за использование цифровых услуг VelTon.\n\n"
        "<b>1. Общие положения</b>\n"
        "1.1. Доступ к инфраструктуре является цифровым товаром (услугой), предоставляемым в полном объеме сразу после оплаты.\n"
        "1.2. Возврат средств возможен в случае возникновения неустранимых технических проблем со стороны сервиса, "
        "препятствующих использованию доступа.\n\n"
        "<b>2. Условия оформления возврата</b>\n"
        "2.1. Пользователь вправе запросить возврат средств в течение первых 24 часов с момента первой оплаты, "
        "если сервис объективно не функционирует и служба поддержки не смогла устранить проблему.\n"
        "2.2. Возврат не осуществляется, если:\n"
        "- Истек 24-часовой период с момента активации;\n"
        "- Проблема вызвана ограничениями со стороны интернет-провайдера или оборудования Пользователя;\n"
        "- Доступ был заблокирован за нарушение правил пользовательского соглашения.\n\n"
        "<b>3. Процедура возврата</b>\n"
        "3.1. Для оформления заявки необходимо направить обращение в службу поддержки бота с указанием номера заказа, "
        "Telegram ID и описанием проблемы.\n"
        "3.2. Срок рассмотрения заявки составляет до 3 рабочих дней.\n"
        "3.3. При одобрении возврат производится на те же реквизиты, с которых осуществлялась оплата."

    ),
}


# 2. Реакция бота на нажатие кнопки "ℹ️ О сервисе"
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


# 3. Реакция бота на нажатие любой из 3 кнопок документов
@router.callback_query(F.data.startswith("legal:"))
async def show_legal_document(callback: CallbackQuery) -> None:
    doc_key = callback.data.split(":")[1]  # type: ignore[union-attr]
    text = LEGAL_TEXTS.get(doc_key, "❌ Документ не найден.")

    await callback.message.edit_text(  # type: ignore[union-attr]
        text,
        reply_markup=back_to_about_kb(),
        parse_mode="HTML",
    )
    await callback.answer()