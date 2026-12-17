"""Referral dashboard and bonus withdrawals."""

import html
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from bot.config import TRAFFIC_PACKS, settings
from bot.database import crud
from bot.keyboards.inline import advertiser_referral_kb, back_kb, bonus_withdraw_cancel_kb, user_referral_kb
from bot.services.referral import ADVERTISER_COMMISSION_PERCENT, FIRST_MONTH_BONUS, MIN_BONUS_WITHDRAWAL, RENEWAL_MONTH_BONUS, format_money
from bot.utils.notify import notify_admins

router = Router(name="referrals")


class BonusWithdrawState(StatesGroup):
    waiting_amount = State()
    waiting_requisites = State()


def _number(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def _withdrawal_hint(balance: int) -> str:
    remaining = MIN_BONUS_WITHDRAWAL - balance
    if remaining > 0:
        return (
            f"До минимальной суммы не хватает <b>{_number(remaining)} б.</b>\n"
            "Когда накопишь нужную сумму, здесь появится кнопка «Вывести бонусы»."
        )
    return (
        "Нажми <b>«Вывести бонусы»</b>, введи сумму и отправь номер карты "
        "или телефон и название банка для СБП. "
        "Статус заявки смотри в разделе «История выводов»."
    )


@router.callback_query(F.data == "referral")
async def show_referral(callback: CallbackQuery) -> None:
    """Show referral info."""
    user = await crud.get_user(callback.from_user.id)
    if not user:
        await callback.answer("Ошибка", show_alert=True)
        return

    referrals = await crud.count_referrals(callback.from_user.id)
    rewarded = await crud.count_rewarded_referrals(callback.from_user.id)
    bonus_balance = await crud.get_bonus_balance(callback.from_user.id)
    bot_info = await callback.bot.get_me()  # type: ignore[union-attr]
    ref_code = user.referral_code or str(callback.from_user.id)
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{ref_code}"

    if user.is_advertiser:
        totals = await crud.get_advertiser_totals(callback.from_user.id)
        payers = await crud.count_advertiser_payers(callback.from_user.id)
        payouts_enabled = settings.advertiser_payouts_enabled
        pending_totals: dict = {}
        paid_totals: dict = {}
        available_totals: dict = {}

        def money_lines(values: dict, empty: str = "• —") -> str:
            if not values:
                return empty
            return "\n".join(
                f"• {format_money(total, currency)}"
                for currency, total in sorted(values.items())
            )

        if payouts_enabled:
            pending_totals = await crud.get_advertiser_payout_totals(
                callback.from_user.id, statuses=["pending"]
            )
            paid_totals = await crud.get_advertiser_payout_totals(
                callback.from_user.id, statuses=["paid"]
            )
            available_totals = await crud.get_advertiser_available_totals(
                callback.from_user.id
            )

        text = (
            f"💼 <b>Партнёрская программа VelTon</b>\n\n"
            f"Ты получаешь <b>{ADVERTISER_COMMISSION_PERCENT}%</b> с каждой "
            f"оплаты приглашённых пользователей.\n\n"
            f"🔗 Твоя ссылка:\n"
            f"<code>{ref_link}</code>\n\n"
            f"👥 Приглашено: <b>{referrals}</b>\n"
            f"✅ Оплатили: <b>{payers}</b>\n\n"
            f"💰 <b>Начислено:</b>\n{money_lines(totals)}"
        )
        if payouts_enabled:
            text += (
                f"\n\n⏳ <b>В заявках:</b>\n{money_lines(pending_totals)}"
                f"\n\n✅ <b>Выплачено:</b>\n{money_lines(paid_totals)}"
                f"\n\n💵 <b>Доступно к выводу:</b>\n"
                f"{money_lines(available_totals, '• Нет доступных сумм')}"
            )

        await callback.message.edit_text(  # type: ignore[union-attr]
            text,
            reply_markup=advertiser_referral_kb(
                show_withdraw=bool(available_totals) and payouts_enabled,
                show_history=payouts_enabled,
            ),
            parse_mode="HTML",
        )
        await callback.answer()
        return

    pack_rewards = ", ".join(
        f"{p['bonus']} за {p['traffic_gb']} ГБ" for p in TRAFFIC_PACKS.values()
    )
    text = (
        "🎁 <b>Бонусы за друзей</b>\n\n"
        f"Поделись ссылкой с друзьями. За первый оплаченный месяц каждого друга "
        f"ты получишь <b>{FIRST_MONTH_BONUS} бонусов</b>, за каждый следующий — "
        f"<b>{RENEWAL_MONTH_BONUS}</b>.\n"
        f"Бонусы за покупку трафика — {pack_rewards}.\n\n"
        f"🔗 <code>{ref_link}</code>\n"
        f"👥 Приглашено: <b>{referrals}</b> · Оплатили: <b>{rewarded}</b>\n\n"
        f"💰 Баланс: <b>{_number(bonus_balance)} б.</b> ({_number(bonus_balance)} ₽)\n"
        "1 бонус = 1 ₽. Бонусами можно оплатить до 100% стоимости подписки или пакета трафика.\n\n"
        f"💸 <b>Вывод на карту или через СБП</b>\n"
        f"Минимальная сумма — <b>{_number(MIN_BONUS_WITHDRAWAL)} бонусов</b>.\n"
        f"{_withdrawal_hint(bonus_balance)}"
    )

    await callback.message.edit_text(  # type: ignore[union-attr]
        text,
        reply_markup=user_referral_kb(can_withdraw=bonus_balance >= MIN_BONUS_WITHDRAWAL),
        parse_mode="HTML",
    )
    await callback.answer()


# ═══════════════════════════════════════════════════════════════
#  USER BONUS WITHDRAWAL (>= 3000 bonuses)
# ═══════════════════════════════════════════════════════════════

BONUS_WITHDRAW_STATUS_LABELS = {
    "pending": "⏳ В обработке",
    "paid": "✅ Выплачено",
    "rejected": "❌ Отклонено",
}


@router.callback_query(F.data == "bonus_withdraw")
async def bonus_withdraw_start(
    callback: CallbackQuery, state: FSMContext
) -> None:
    """Recheck the balance even if the user tapped an old menu."""
    balance = await crud.get_bonus_balance(callback.from_user.id)
    if balance < MIN_BONUS_WITHDRAWAL:
        await callback.message.edit_text(
            "💸 <b>Как вывести бонусы?</b>\n\n"
            f"Твой баланс — <b>{_number(balance)} б.</b>\n"
            f"Для вывода нужно минимум <b>{_number(MIN_BONUS_WITHDRAWAL)} бонусов</b>.\n"
            f"{_withdrawal_hint(balance)}\n\n"
            "1️⃣ В разделе «Бонусы за друзей» нажми <b>«Вывести бонусы»</b>.\n\n"
            "2️⃣ Отправь боту сумму целым числом. Следующим сообщением укажи "
            "<b>номер карты</b> или <b>телефон и банк для СБП</b>.\n\n"
            "3️⃣ Бот создаст заявку и спишет бонусы. Следи за статусом в разделе "
            "<b>«История выводов»</b>. Если заявку отклонят, бонусы вернутся на баланс.",
            reply_markup=back_kb("referral"),
            parse_mode="HTML",
        )
        await callback.answer()
        return

    await state.set_state(BonusWithdrawState.waiting_amount)
    await callback.message.edit_text(  # type: ignore[union-attr]
        "💸 <b>Шаг 1 из 2 · Сумма вывода</b>\n\n"
        f"На балансе <b>{_number(balance)} б.</b> ({_number(balance)} ₽). "
        f"Минимум для вывода — <b>{_number(MIN_BONUS_WITHDRAWAL)} б.</b>\n\n"
        f"Отправь сумму целым числом, например <code>{MIN_BONUS_WITHDRAWAL}</code>. "
        "На следующем шаге укажи реквизиты карты или СБП.\n\n"
        "Для отмены нажми кнопку ниже или напиши /cancel.",
        reply_markup=bonus_withdraw_cancel_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "bonus_withdraw_cancel")
async def bonus_withdraw_cancel(
    callback: CallbackQuery, state: FSMContext
) -> None:
    await state.clear()
    balance = await crud.get_bonus_balance(callback.from_user.id)
    await callback.message.edit_text(  # type: ignore[union-attr]
        "❌ Заявка на вывод отменена.",
        reply_markup=user_referral_kb(can_withdraw=balance >= MIN_BONUS_WITHDRAWAL),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(BonusWithdrawState.waiting_amount)
async def bonus_withdraw_amount(message: Message, state: FSMContext) -> None:
    if not message.from_user:
        return

    if (message.text or "").strip() == "/cancel":
        await state.clear()
        balance = await crud.get_bonus_balance(message.from_user.id)
        await message.answer(
            "❌ Заявка на вывод отменена.",
            reply_markup=user_referral_kb(can_withdraw=balance >= MIN_BONUS_WITHDRAWAL),
        )
        return

    raw = (message.text or "").replace(" ", "").strip()
    if not raw.isdigit():
        await message.answer(
            f"❌ Введи целую сумму числом, например <code>{MIN_BONUS_WITHDRAWAL}</code>.",
            parse_mode="HTML",
        )
        return

    amount = int(raw)
    balance = await crud.get_bonus_balance(message.from_user.id)
    if amount < MIN_BONUS_WITHDRAWAL:
        await message.answer(
            f"❌ Минимальная сумма вывода — <b>{MIN_BONUS_WITHDRAWAL} бонусов</b>.",
            parse_mode="HTML",
        )
        return
    if amount > balance:
        await message.answer(
            f"❌ На балансе только <b>{balance} бонусов</b>.",
            parse_mode="HTML",
        )
        return

    await state.set_state(BonusWithdrawState.waiting_requisites)
    await state.update_data(amount=amount)
    await message.answer(
        "💳 <b>Шаг 2 из 2 · Куда перевести деньги?</b>\n\n"
        f"Сумма выплаты — <b>{_number(amount)} ₽</b>.\n"
        "Выбери способ выплаты и отправь реквизиты одним сообщением.\n\n"
        "• <b>На карту</b> — только номер карты.\n"
        "• <b>Через СБП</b> — номер телефона и название банка.\n\n"
        "Не отправляй PIN, CVV или коды из СМС.\n\n"
        f"После отправки бот создаст заявку и спишет <b>{_number(amount)} б.</b> "
        "Если заявку отклонят, бонусы вернутся на баланс.\n\n"
        "Для отмены нажми кнопку ниже или напиши /cancel.",
        reply_markup=bonus_withdraw_cancel_kb(),
        parse_mode="HTML",
    )


@router.message(BonusWithdrawState.waiting_requisites)
async def bonus_withdraw_requisites(message: Message, state: FSMContext) -> None:
    if not message.from_user:
        return

    text = (message.text or "").strip()
    if text == "/cancel":
        await state.clear()
        balance = await crud.get_bonus_balance(message.from_user.id)
        await message.answer(
            "❌ Заявка на вывод отменена.",
            reply_markup=user_referral_kb(can_withdraw=balance >= MIN_BONUS_WITHDRAWAL),
        )
        return

    if len(text) < 5:
        await message.answer("❌ Укажи корректные реквизиты для выплаты.")
        return

    data = await state.get_data()
    amount = int(data.get("amount") or 0)
    await state.clear()

    withdrawal = await crud.create_bonus_withdrawal(
        telegram_id=message.from_user.id,
        amount=amount,
        requisites=text,
    )
    if not withdrawal:
        balance = await crud.get_bonus_balance(message.from_user.id)
        await message.answer(
            "❌ Не удалось создать заявку (недостаточно бонусов).",
            reply_markup=user_referral_kb(can_withdraw=balance >= MIN_BONUS_WITHDRAWAL),
        )
        return

    balance = await crud.get_bonus_balance(message.from_user.id)
    user_label = (
        f"@{message.from_user.username}"
        if message.from_user.username
        else html.escape(message.from_user.full_name)
    )
    await notify_admins(
        "🎁 <b>Новая заявка на вывод бонусов</b>\n\n"
        f"Заявка: <code>#{withdrawal.id}</code>\n"
        f"Пользователь: {user_label} (<code>{message.from_user.id}</code>)\n"
        f"Сумма: <b>{amount} б. ({amount} ₽)</b>\n"
        f"Реквизиты: <code>{html.escape(text)}</code>\n\n"
        "Обработать можно в /admin → «🎁 Выводы бонусов»."
    )

    await message.answer(
        f"✅ <b>Заявка #{withdrawal.id} создана!</b>\n\n"
        f"Сумма: <b>{amount} ₽</b>\n"
        f"Реквизиты: <code>{html.escape(text)}</code>\n"
        f"Остаток на балансе: <b>{balance} б.</b>\n\n"
        "Статус можно проверить в разделе «История выводов». Когда деньги отправят, мы сообщим тебе.",
        reply_markup=user_referral_kb(can_withdraw=balance >= MIN_BONUS_WITHDRAWAL),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "bonus_history")
async def bonus_withdraw_history(callback: CallbackQuery) -> None:
    """Show user's bonus withdrawal history."""
    withdrawals = await crud.get_user_bonus_withdrawals(callback.from_user.id, limit=15)

    if not withdrawals:
        text = "📜 <b>История выводов бонусов</b>\n\nЗаявок на вывод пока не было."
    else:
        lines = ["📜 <b>История выводов бонусов</b>", ""]
        for w in withdrawals:
            status_label = BONUS_WITHDRAW_STATUS_LABELS.get(w.status, w.status)
            dt = w.created_at.strftime("%d.%m.%Y") if w.created_at else "—"
            lines.append(f"{status_label} — <b>#{w.id}</b>: {w.amount} ₽ ({dt})")
        text = "\n".join(lines)

    await callback.message.edit_text(  # type: ignore[union-attr]
        text,
        reply_markup=back_kb("referral"),
        parse_mode="HTML",
    )
    await callback.answer()
