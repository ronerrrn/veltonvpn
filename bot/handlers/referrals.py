"""Referral dashboard and bonus withdrawals."""

import html
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from bot.config import settings
from bot.database import crud
from bot.keyboards.inline import advertiser_referral_kb, bonus_withdraw_cancel_kb, user_referral_kb
from bot.services.referral import ADVERTISER_COMMISSION_PERCENT, FIRST_MONTH_BONUS, MIN_BONUS_WITHDRAWAL, RENEWAL_MONTH_BONUS, format_money
from bot.utils.notify import notify_admins

router = Router(name="referrals")


class BonusWithdrawState(StatesGroup):
    waiting_amount = State()
    waiting_requisites = State()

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

    text = (
        f"👥 <b>Реферальная программа</b>\n\n"
        f"Приглашай друзей и получай бонусы (<b>1 бонус = 1 ₽</b>):\n"
        f"• <b>+{FIRST_MONTH_BONUS} бонусов</b> за первый оплаченный месяц друга\n"
        f"• <b>+{RENEWAL_MONTH_BONUS} бонусов</b> за каждый следующий оплаченный месяц\n\n"
        f"Бонусами можно оплатить <b>до 100%</b> подписки или вывести "
        f"от <b>{MIN_BONUS_WITHDRAWAL} бонусов</b>.\n\n"
        f"🔗 Твоя реферальная ссылка:\n"
        f"<code>{ref_link}</code>\n\n"
        f"👥 Приглашено друзей: <b>{referrals}</b>\n"
        f"✅ Оформили подписку: <b>{rewarded}</b>\n"
        f"🎁 Бонусный баланс: <b>{bonus_balance} б.</b> ({bonus_balance} ₽)"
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
    """Start bonus withdrawal request for regular users."""
    balance = await crud.get_bonus_balance(callback.from_user.id)
    if balance < MIN_BONUS_WITHDRAWAL:
        await callback.answer(
            f"Минимальная сумма вывода — {MIN_BONUS_WITHDRAWAL} бонусов",
            show_alert=True,
        )
        return

    await state.set_state(BonusWithdrawState.waiting_amount)
    await state.update_data(balance=balance)

    await callback.message.edit_text(  # type: ignore[union-attr]
        "💸 <b>Вывод бонусов</b>\n\n"
        f"Доступно: <b>{balance} б.</b> ({balance} ₽)\n"
        f"Минимум для вывода: <b>{MIN_BONUS_WITHDRAWAL} б.</b>\n\n"
        "Введи сумму к выводу целым числом (например <code>3000</code>).\n"
        "Для отмены нажми кнопку ниже или напиши /cancel",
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
        "💳 <b>Реквизиты для выплаты</b>\n\n"
        f"Сумма: <b>{amount} б.</b> ({amount} ₽)\n\n"
        "Отправь номер карты / СБП (телефон + банк) одним сообщением.\n"
        "Для отмены нажми кнопку ниже или напиши /cancel",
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
        "Мы уведомим тебя, как только выплата будет выполнена.",
        reply_markup=user_referral_kb(can_withdraw=balance >= MIN_BONUS_WITHDRAWAL),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "bonus_history")
async def bonus_withdraw_history(callback: CallbackQuery) -> None:
    """Show user's bonus withdrawal history."""
    withdrawals = await crud.get_user_bonus_withdrawals(callback.from_user.id, limit=15)
    balance = await crud.get_bonus_balance(callback.from_user.id)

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
        reply_markup=user_referral_kb(can_withdraw=balance >= MIN_BONUS_WITHDRAWAL),
        parse_mode="HTML",
    )
    await callback.answer()
