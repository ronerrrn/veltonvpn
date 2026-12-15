"""VelTon VPN Bot — Inline Keyboards."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from bot.config import PLANS, settings

# ═══════════════════════════════════════════════════════════════
#  MAIN MENU
# ═══════════════════════════════════════════════════════════════

def pay_miniapp_kb() -> InlineKeyboardMarkup:
    """Single-button keyboard opening the payment tab in the Mini App."""
    base_url = settings.site_domain.rstrip("/")
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🛒 Оплатить подписку",
                    web_app=WebAppInfo(url=f"{base_url}/app?tab=pay"),
                    style="success",
                )
            ]
        ]
    )


def main_menu_kb() -> InlineKeyboardMarkup:
    base_url = settings.site_domain.rstrip("/")
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🛒 Оплатить подписку",
                    web_app=WebAppInfo(url=f"{base_url}/app?tab=pay"),
                    style="success",
                ),
            ],
            #[
            #   InlineKeyboardButton(
            #        text="👤 Мой профиль ",
            #        web_app=WebAppInfo(url=f"{base_url}/app"),
            #        style="success",
            #    ),
            #],
            #[
            #   InlineKeyboardButton(
            #        text="📊 Моя подписка",
            #        callback_data="my_sub",
            #        #style="primary",
            #    ),
            #],
            [
                InlineKeyboardButton(
                    text="🎁 Бонусы за друзей",
                    callback_data="referral",
                    #style="primary",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🎟 Ввести промокод",
                    callback_data="promo_activate",
                    #style="danger",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="ℹ️ Подробнее о нас",
                    callback_data="about",
                    #style="danger",
                ),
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

def payment_method_kb(
    plan_key: str,
    action: str = "buy",
    bonus_balance: int = 0,
) -> InlineKeyboardMarkup:
    plan = PLANS[plan_key]
    plan_rub = int(plan["rub"])
    rows = []

    if bonus_balance >= plan_rub:
        rows.append([
            InlineKeyboardButton(
                text=f"🎁 Оплатить бонусами (100% — {plan_rub} б.)",
                callback_data=f"pay:bonus:{action}:{plan_key}",
            )
        ])
    elif bonus_balance > 0:
        discounted = plan_rub - bonus_balance
        rows.append([
            InlineKeyboardButton(
                text=f"🎁 СБП со скидкой −{bonus_balance} б. ({discounted} ₽)",
                callback_data=f"pay:rub_bonus:{action}:{plan_key}",
            )
        ])

    rows.extend([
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
    ])

    return InlineKeyboardMarkup(inline_keyboard=rows)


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
                InlineKeyboardButton(
                    text="👤 Мой профиль",
                    web_app=WebAppInfo(
                        url=f"{settings.site_domain.rstrip('/')}/app"
                    ),
                ),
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
            [
                InlineKeyboardButton(text="📣 Рекламодатели", callback_data="admin:advertisers"),
                InlineKeyboardButton(text="🎁 Выводы бонусов", callback_data="admin:bonus_withdrawals"),
            ],
            [InlineKeyboardButton(text="◀️ Главное меню", callback_data="back_main")],
        ]
    )


def admin_advertisers_kb() -> InlineKeyboardMarkup:
    """Advertiser (50% revenue share) management menu."""
    rows = [
        [
            InlineKeyboardButton(
                text="➕ Включить программу 50%",
                callback_data="admin:adv_add",
            )
        ],
        [
            InlineKeyboardButton(
                text="➖ Отключить программу",
                callback_data="admin:adv_remove",
            )
        ],
        [
            InlineKeyboardButton(
                text="📋 Список и заработок",
                callback_data="admin:adv_list",
            )
        ],
    ]
    if settings.advertiser_payouts_enabled:
        rows.append(
            [
                InlineKeyboardButton(
                    text="💸 Заявки на выплату",
                    callback_data="admin:adv_payouts",
                )
            ]
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text="📜 История выплат",
                    callback_data="admin:adv_payout_history",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="admin:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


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

def advertiser_referral_kb(
    show_withdraw: bool = True,
    show_history: bool = True,
) -> InlineKeyboardMarkup:
    """Keyboard for the advertiser's partner screen."""
    rows = []
    if show_withdraw:
        rows.append(
            [InlineKeyboardButton(text="💸 Запросить выплату", callback_data="adv_withdraw")]
        )
    if show_history:
        rows.append(
            [InlineKeyboardButton(text="📜 История выплат", callback_data="adv_history")]
        )
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


ADVERTISER_CURRENCY_LABELS = {
    "RUB": "₽ Рубли (RUB)",
    "XTR": "⭐ Stars",
    "USDT": "$ USDT",
    "USD": "$ USD",
}


def advertiser_withdraw_currency_kb(currencies) -> InlineKeyboardMarkup:
    """Currency picker for an advertiser withdrawal request."""
    rows = []
    for currency in currencies:
        cur = str(currency).upper()
        label = ADVERTISER_CURRENCY_LABELS.get(cur, cur)
        rows.append(
            [InlineKeyboardButton(text=label, callback_data=f"adv_cur:{cur}")]
        )
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="referral")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def advertiser_withdraw_cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data="referral")]
        ]
    )


def advertiser_history_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад", callback_data="referral")]
        ]
    )


def user_referral_kb(can_withdraw: bool = False) -> InlineKeyboardMarkup:
    rows = []
    if can_withdraw:
        rows.append([
            InlineKeyboardButton(
                text="💸 Вывести бонусы",
                callback_data="bonus_withdraw",
            )
        ])
    rows.append([
        InlineKeyboardButton(
            text="📜 История выводов",
            callback_data="bonus_history",
        )
    ])
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def bonus_withdraw_cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data="bonus_withdraw_cancel")]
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
                    text="💳 Правила возврата",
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


