"""VelTon VPN Bot — Inline Keyboards."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.config import PLANS, settings


# ═══════════════════════════════════════════════════════════════
#  MAIN MENU
# ═══════════════════════════════════════════════════════════════

def main_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🛒 Оформить подписку", callback_data="buy"),
                InlineKeyboardButton(text="👤 Мой профиль", callback_data="profile"),
            ],
            [
                InlineKeyboardButton(text="📊 Моя подписка", callback_data="my_sub"),
                InlineKeyboardButton(text="🔄 Продлить", callback_data="extend"),
            ],
            [
                InlineKeyboardButton(text="📱 Инструкция", callback_data="howto"),
                InlineKeyboardButton(text="👥 Реферальная", callback_data="referral"),
            ],
            [
                InlineKeyboardButton(text="🎟 Промокод", callback_data="promo_activate"),
            ],
            [
                InlineKeyboardButton(text="ℹ️ О сервисе",callback_data="about" ),
            ],
            [
                InlineKeyboardButton(text="💬 Поддержка", url=settings.support_chat_url),
                InlineKeyboardButton(text="📢 Канал", url=settings.channel_url),
            ],
        ]
    )


# ═══════════════════════════════════════════════════════════════
#  TARIFF SELECTION
# ═══════════════════════════════════════════════════════════════

def plans_kb(action: str = "buy") -> InlineKeyboardMarkup:
    """Keyboard with available tariff plans."""
    buttons = []
    for key, plan in PLANS.items():
        label = f"{plan['emoji']} {plan['name']} — ⭐{plan['stars']} / ${plan['usd']} / {plan['rub']}₽"
        buttons.append(
            [InlineKeyboardButton(text=label, callback_data=f"plan:{action}:{key}")]
        )
    buttons.append(
        [InlineKeyboardButton(text="◀️ Назад", callback_data="back_main")]
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


# ═══════════════════════════════════════════════════════════════
#  PAYMENT METHOD
# ═══════════════════════════════════════════════════════════════

def payment_method_kb(plan_key: str, action: str = "buy") -> InlineKeyboardMarkup:
    plan = PLANS[plan_key]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"⭐ Telegram Stars ({plan['stars']} Stars)",
                    callback_data=f"pay:stars:{action}:{plan_key}",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"💰 CryptoBot (${plan['usd']} USDT)",
                    callback_data=f"pay:crypto:{action}:{plan_key}",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"💳 Рублями ({plan['rub']}₽)",
                    callback_data=f"pay:rub:{action}:{plan_key}",
                )
            ],
            [InlineKeyboardButton(text="◀️ Назад", callback_data=f"{action}")],
        ]
    )


# ═══════════════════════════════════════════════════════════════
#  SUBSCRIPTION INFO
# ═══════════════════════════════════════════════════════════════

def subscription_kb(sub_url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📋 Скопировать ссылку подписки",
                    callback_data="copy_sub_url",
                )
            ],
            [
                InlineKeyboardButton(text="🔄 Продлить подписку", callback_data="extend"),
            ],
            [
                InlineKeyboardButton(text="📊 Использование трафика", callback_data="usage"),
            ],
            [InlineKeyboardButton(text="◀️ Главное меню", callback_data="back_main")],
        ]
    )


# ═══════════════════════════════════════════════════════════════
#  HOW-TO INSTRUCTIONS
# ═══════════════════════════════════════════════════════════════

def howto_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📱 iOS", callback_data="howto:ios"),
                InlineKeyboardButton(text="🤖 Android", callback_data="howto:android"),
            ],
            [
                InlineKeyboardButton(text="💻 Windows", callback_data="howto:windows"),
                InlineKeyboardButton(text="🍎 macOS", callback_data="howto:macos"),
            ],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_main")],
        ]
    )


# ═══════════════════════════════════════════════════════════════
#  CONFIRM / CANCEL
# ═══════════════════════════════════════════════════════════════

def confirm_kb(callback_prefix: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"{callback_prefix}:confirm"),
                InlineKeyboardButton(text="❌ Отмена", callback_data="back_main"),
            ]
        ]
    )


def back_kb(callback_data: str = "back_main") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад", callback_data=callback_data)]
        ]
    )


# ═══════════════════════════════════════════════════════════════
#  ADMIN
# ═══════════════════════════════════════════════════════════════

def admin_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 Статистика", callback_data="admin:stats"),
                InlineKeyboardButton(text="👥 Пользователи", callback_data="admin:users"),
            ],
            [
                InlineKeyboardButton(text="🔧 Marzban", callback_data="admin:marzban"),
                InlineKeyboardButton(text="📣 Рассылка", callback_data="admin:broadcast"),
            ],
            [
                InlineKeyboardButton(text="🎁 Выдать подписку", callback_data="admin:grant"),
                InlineKeyboardButton(text="🎟 Промокоды", callback_data="admin:promo"),
            ],
            [InlineKeyboardButton(text="◀️ Главное меню", callback_data="back_main")],
        ]
    )


def admin_promo_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="➕ Создать промокод", callback_data="admin:promo_create"),
            ],
            [
                InlineKeyboardButton(text="📋 Список промокодов", callback_data="admin:promo_list"),
            ],
            [
                InlineKeyboardButton(text="🗑 Удалить промокод", callback_data="admin:promo_delete"),
            ],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="admin:back")],
        ]
        
    )
def about_kb() -> InlineKeyboardMarkup:
    """Меню с тремя документами."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔒 Политика конфиденциальности",
                    callback_data="legal:privacy",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📄 Пользовательское соглашение",
                    callback_data="legal:terms",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔐 Обработка персональных данных",
                    callback_data="legal:pd",
                )
            ],
            [
                InlineKeyboardButton(text="◀️ Назад в меню", callback_data="back_main")
            ],
        ]
    )


def back_to_about_kb() -> InlineKeyboardMarkup:
    """Кнопки под открытым текстом документа."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="◀️ Назад к документам", callback_data="about")
            ],
            [
                InlineKeyboardButton(text="🏠 В главное меню", callback_data="back_main")
            ],
        ]
    )