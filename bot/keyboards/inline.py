"""VelTon VPN Bot — Inline Keyboards."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from bot.config import PLANS, settings


# ═══════════════════════════════════════════════════════════════
#  MAIN MENU
# ═══════════════════════════════════════════════════════════════

def main_menu_kb() -> InlineKeyboardMarkup:
    base_url = settings.site_domain.rstrip("/")
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🛒 Оплатить подписку",
                    web_app=WebAppInfo(url=f"{base_url}/app?tab=pay"),
                ),
                InlineKeyboardButton(
                    text="👤 Мой профиль ",
                    web_app=WebAppInfo(url=f"{base_url}/app"),
                ),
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
                InlineKeyboardButton(text="ℹ️ О сервисе", callback_data="about"),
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
                    url="https://telegra.ph/Politika-konfidencialnosti-11-12-136",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📄 Пользовательское соглашение",
                    url="https://telegra.ph/Polzovatelskoe-soglashenie-11-12-66",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔐 Обработка персональных данных",
                    url="https://telegra.ph/Obrabotka-personalnyh-dannyh-11-12-2",
                )
            ],
            [
                InlineKeyboardButton(text="💬 Поддержка", url=settings.support_chat_url),
                InlineKeyboardButton(text="📢 Канал", url=settings.channel_url),
            ],
            [
                InlineKeyboardButton(text="◀️ Назад в меню", callback_data="back_main")
            ],
        ]
    )


