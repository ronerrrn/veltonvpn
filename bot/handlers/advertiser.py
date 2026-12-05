"""VelTon VPN Bot — Advertiser withdrawal requests & payout history."""

import html
import math

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from loguru import logger

from bot.config import settings
from bot.database import crud
from bot.keyboards.inline import (
    advertiser_history_kb,
    advertiser_referral_kb,
    advertiser_withdraw_cancel_kb,
    advertiser_withdraw_currency_kb,
)
from bot.services.referral import format_money
from bot.utils.notify import notify_admins

router = Router(name="advertiser")


class WithdrawState(StatesGroup):
    waiting_amount = State()
    waiting_requisites = State()


STATUS_LABELS = {
    "pending": "⏳ В обработке",
    "paid": "✅ Выплачено",
    "rejected": "❌ Отклонено",
}


async def _is_advertiser(telegram_id: int) -> bool:
    user = await crud.get_user(telegram_id)
    return bool(user and user.is_advertiser)


# ═══════════════════════════════════════════════════════════════
#  WITHDRAWAL REQUEST
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "adv_withdraw")
async def adv_withdraw_start(callback: CallbackQuery) -> None:
    """Start a withdrawal request: pick a currency."""
    if not await _is_advertiser(callback.from_user.id):
        await callback.answer("⛔ Раздел только для рекламодателей", show_alert=True)
        return

    if not settings.advertiser_payouts_enabled:
        await callback.answer(
            "Заявки на выплату временно отключены", show_alert=True
        )
        return

    available = await crud.get_advertiser_available_totals(callback.from_user.id)
    if not available:
        await callback.answer(
            "Пока нет доступных сумм к выводу", show_alert=True
        )
        return

    lines = "\n".join(
        f"• {format_money(amount, currency)}"
        for currency, amount in sorted(available.items())
    )
    await callback.message.edit_text(  # type: ignore[union-attr]
        "💸 <b>Заявка на выплату</b>\n\n"
        f"Доступно к выводу:\n{lines}\n\n"
        "Выбери валюту выплаты 👇",
        reply_markup=advertiser_withdraw_currency_kb(sorted(available)),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("adv_cur:"))
async def adv_withdraw_currency(
    callback: CallbackQuery, state: FSMContext
) -> None:
    """Remember the currency and ask for the amount."""
    if not await _is_advertiser(callback.from_user.id):
        await callback.answer("⛔ Раздел только для рекламодателей", show_alert=True)
        return

    currency = (callback.data or "").split(":", 1)[1].upper()
    available = await crud.get_advertiser_available_totals(callback.from_user.id)
    limit = available.get(currency)

    if not limit:
        await callback.answer(
            "Нет доступной суммы в этой валюте", show_alert=True
        )
        return

    await state.set_state(WithdrawState.waiting_amount)
    await state.update_data(currency=currency, limit=limit)

    await callback.message.edit_text(  # type: ignore[union-attr]
        "💸 <b>Заявка на выплату</b>\n\n"
        f"Валюта: <b>{currency}</b>\n"
        f"Доступно: <b>{format_money(limit, currency)}</b>\n\n"
        "Введи сумму к выводу числом (например <code>100</code>).\n"
        "Для отмены напиши /cancel",
        reply_markup=advertiser_withdraw_cancel_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(WithdrawState.waiting_amount)
async def adv_withdraw_amount(message: Message, state: FSMContext) -> None:
    """Validate the requested amount and ask for requisites."""
    if not message.from_user:
        return

    if (message.text or "").strip() == "/cancel":
        await state.clear()
        await message.answer(
            "❌ Заявка отменена.",
            reply_markup=advertiser_referral_kb(),
        )
        return

    if not await _is_advertiser(message.from_user.id):
        await state.clear()
        await message.answer("⛔ Раздел только для рекламодателей.")
        return
    if not settings.advertiser_payouts_enabled:
        await state.clear()
        await message.answer("Заявки на выплату временно отключены.")
        return

    data = await state.get_data()
    currency = data.get("currency")
    limit = float(data.get("limit") or 0)

    raw = (message.text or "").replace(",", ".").replace(" ", "").strip()
    try:
        amount = round(float(raw), 2)
    except (TypeError, ValueError):
        await message.answer(
            "❌ Введи сумму числом, например <code>100</code>.",
            parse_mode="HTML",
        )
        return

    if not math.isfinite(amount) or amount <= 0:
        await message.answer("❌ Сумма должна быть больше нуля.")
        return

    if amount > limit:
        await message.answer(
            f"❌ Максимум к выводу: <b>{format_money(limit, currency)}</b>.",
            parse_mode="HTML",
        )
        return

    await state.set_state(WithdrawState.waiting_requisites)
    await state.update_data(amount=amount)

    await message.answer(
        "💸 <b>Заявка на выплату</b>\n\n"
        f"Сумма: <b>{format_money(amount, currency)}</b>\n\n"
        "Отправь реквизиты для выплаты одним сообщением:\n"
        "например номер карты, телефон СБП или адрес USDT-кошелька.\n\n"
        "Для отмены напиши /cancel",
        reply_markup=advertiser_withdraw_cancel_kb(),
        parse_mode="HTML",
    )


@router.message(WithdrawState.waiting_requisites)
async def adv_withdraw_requisites(message: Message, state: FSMContext) -> None:
    """Create the pending payout and notify admins."""
    if not message.from_user:
        return

    if (message.text or "").strip() == "/cancel":
        await state.clear()
        await message.answer(
            "❌ Заявка отменена.",
            reply_markup=advertiser_referral_kb(),
        )
        return

    if not await _is_advertiser(message.from_user.id):
        await state.clear()
        await message.answer("⛔ Раздел только для рекламодателей.")
        return
    if not settings.advertiser_payouts_enabled:
        await state.clear()
        await message.answer("Заявки на выплату временно отключены.")
        return

    requisites = (message.text or "").strip()
    if len(requisites) < 3:
        await message.answer(
            "❌ Реквизиты слишком короткие. Отправь их текстом ещё раз."
        )
        return
    if len(requisites) > 500:
        await message.answer("❌ Реквизиты слишком длинные (максимум 500 символов).")
        return

    data = await state.get_data()
    currency = data.get("currency")
    amount = float(data.get("amount") or 0)
    await state.clear()

    # Re-check the balance: another request could have been created meanwhile.
    available = await crud.get_advertiser_available_totals(message.from_user.id)
    if (
        not currency
        or not math.isfinite(amount)
        or amount <= 0
        or amount > available.get(currency, 0)
    ):
        await message.answer(
            "❌ Недостаточно средств для этой заявки. Открой раздел заново.",
            reply_markup=advertiser_referral_kb(),
        )
        return

    payout = await crud.create_advertiser_payout(
        advertiser_id=message.from_user.id,
        amount=amount,
        currency=currency,
        requisites=requisites,
    )

    safe_requisites = html.escape(requisites)
    available_after = await crud.get_advertiser_available_totals(
        message.from_user.id
    )

    await message.answer(
        "✅ <b>Заявка на выплату создана</b>\n\n"
        f"Номер: <b>#{payout.id}</b>\n"
        f"Сумма: <b>{format_money(amount, currency)}</b>\n"
        f"Реквизиты: <code>{safe_requisites}</code>\n\n"
        "Статус можно посмотреть в «📜 История выплат». "
        "Мы свяжемся с тобой после обработки заявки.",
        reply_markup=advertiser_referral_kb(
            show_withdraw=bool(available_after),
        ),
        parse_mode="HTML",
    )

    await notify_admins(
        "💸 <b>Новая заявка на выплату</b>\n\n"
        f"Рекламодатель: <code>{message.from_user.id}</code>\n"
        f"Сумма: <b>{format_money(amount, currency)}</b>\n"
        f"Реквизиты: <code>{safe_requisites}</code>\n"
        f"Заявка: <b>#{payout.id}</b>\n\n"
        "Обработать: /admin → 📣 Рекламодатели → 💸 Заявки на выплату"
    )
    logger.info(
        f"Advertiser payout requested: id={payout.id} "
        f"advertiser={message.from_user.id} amount={amount} {currency}"
    )


# ═══════════════════════════════════════════════════════════════
#  PAYOUT HISTORY
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "adv_history")
async def adv_payout_history(callback: CallbackQuery) -> None:
    """Show the advertiser's payout requests."""
    if not await _is_advertiser(callback.from_user.id):
        await callback.answer("⛔ Раздел только для рекламодателей", show_alert=True)
        return

    payouts = await crud.get_advertiser_payouts(callback.from_user.id, limit=30)
    if not payouts:
        text = (
            "📜 <b>История выплат</b>\n\n"
            "Заявок пока нет.\n\n"
            "Создать заявку можно в разделе «👥 Реферальная»."
        )
    else:
        lines = ["📜 <b>История выплат</b>", ""]
        for payout in payouts:
            status = STATUS_LABELS.get(payout.status, payout.status)
            created = (
                payout.created_at.strftime("%d.%m.%Y")
                if payout.created_at
                else "—"
            )
            lines.append(
                f"• <b>#{payout.id}</b> — "
                f"{format_money(payout.amount, payout.currency)}\n"
                f"  {status} • {created}"
            )
        text = "\n".join(lines)

    await callback.message.edit_text(  # type: ignore[union-attr]
        text,
        reply_markup=advertiser_history_kb(),
        parse_mode="HTML",
    )
    await callback.answer()
