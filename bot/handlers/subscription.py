"""VelTon VPN Bot — Subscription purchase & management handlers."""


from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)

from bot.config import DEVICE_LIMIT, PLANS, TRAFFIC_PACKS, checkout_product, get_plan_name
from bot.database.models import TrafficOrder
from bot.database.payments import TrafficUnavailable, traffic_subscription
from bot.database import crud
from bot.handlers import referrals
from bot.keyboards.inline import (
    back_kb,
    howto_kb,
    main_menu_kb,
    payment_method_kb,
    plans_kb,
    subscription_kb,
)
from bot.services.activation import activate_subscription, format_activation_message
from bot.services.promos import PromoError, redeem_promo
from bot.services.marzban import marzban
from bot.services.payment import create_checkout_payment, cryptobot, invoice_matches_payment
from bot.services.platega import platega, transaction_matches_payment
from bot.utils.helpers import (
    format_bytes,
    format_remaining_time,
    resolve_subscription_url,
)
from loguru import logger

router = Router(name="subscription")
router.include_router(referrals.router)


# ── FSM for promo code ───────────────────────────────────────

class PromoState(StatesGroup):
    waiting_code = State()



# ═══════════════════════════════════════════════════════════════
#  BUY FLOW
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "buy")
async def show_plans(callback: CallbackQuery) -> None:
    """Show available tariff plans."""
    text = (
        "🛒 <b>Выбери тариф VelTon</b>\n\n"
        "Каждый тариф включает:\n"
        "• 500 GB трафика в месяц\n"
        "• VLESS + VMess + Shadowsocks\n"
        f"• До {DEVICE_LIMIT} устройств\n"
        "• Поддержка 24/7\n"
    )
    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=plans_kb("buy"), parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data == "traffic")
async def show_traffic(callback: CallbackQuery) -> None:
    async with crud.async_session() as db:
        sub = await traffic_subscription(db, callback.from_user.id)
    if not sub:
        await callback.answer("Нужна действующая подписка с лимитом трафика", show_alert=True)
        return
    rows = [[InlineKeyboardButton(
        text=f"+{pack['traffic_gb']} ГБ · {pack['rub']} ₽", callback_data=f"plan:traffic:{key}",
    )] for key, pack in TRAFFIC_PACKS.items()]
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="my_sub")])
    await callback.message.edit_text(
        "<b>Докупить трафик</b>\n\nПакет действует до конца текущей подписки.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("plan:"))
async def select_plan(callback: CallbackQuery) -> None:
    """User selected a plan → show payment methods."""
    _, action, plan_key = callback.data.split(":")  # type: ignore[union-attr]
    if plan_key in TRAFFIC_PACKS:
        await callback.message.edit_text(
            f"<b>{get_plan_name(plan_key)}</b>\n\nСрок подписки не изменится.",
            reply_markup=payment_method_kb(plan_key, "traffic", await crud.get_bonus_balance(callback.from_user.id)), parse_mode="HTML",
        )
        await callback.answer()
        return

    if plan_key not in PLANS:
        await callback.answer("❌ Неизвестный тариф", show_alert=True)
        return

    plan = PLANS[plan_key]
    bonus_balance = await crud.get_bonus_balance(callback.from_user.id)
    bonus_line = (
        f"\n🎁 Бонусный баланс: <b>{bonus_balance} б.</b> (1 б. = 1 ₽)"
        if bonus_balance > 0
        else ""
    )
    text = (
        f"{plan['emoji']} <b>Тариф: {plan['name']}</b>\n\n"
        f"📅 Срок: {plan['days']} дней\n"
        f"📊 Трафик: {plan['traffic_gb']} GB / мес\n\n"
        f"💰 Цена:\n"
        f"   ⭐ {plan['stars']} Stars\n"
        f"   💰 ${plan['usd']} USDT\n"
        f"   💳 {plan['rub']}₽"
        f"{bonus_line}\n\n"
        f"Выбери способ оплаты 👇"
    )
    await callback.message.edit_text(  # type: ignore[union-attr]
        text,
        reply_markup=payment_method_kb(plan_key, action, bonus_balance=bonus_balance),
        parse_mode="HTML",
    )
    await callback.answer()


# ═══════════════════════════════════════════════════════════════
#  BONUS BALANCE PAYMENT (100%)
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("pay:bonus:"))
async def pay_with_bonus(callback: CallbackQuery) -> None:
    """Pay 100% of an order using bonus currency."""
    parts = (callback.data or "").split(":")
    if len(parts) < 4:
        await callback.answer("❌ Неизвестный тариф", show_alert=True)
        return

    plan_key = parts[3]
    if plan_key not in PLANS and plan_key not in TRAFFIC_PACKS:
        await callback.answer("❌ Неизвестный тариф", show_alert=True)
        return

    plan = checkout_product(plan_key)
    price_rub = int(plan["rub"])
    tg_id = callback.from_user.id

    try:
        payment = await create_checkout_payment(
            telegram_id=tg_id,
            plan_key=plan_key,
            method="bonus",
            amount=0.0,
            currency="RUB",
            bonus_spent=price_rub,
            status="processing",
        )
    except TrafficUnavailable as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    except crud.InsufficientBonus:
        await callback.answer(
            "❌ Недостаточно бонусов для полной оплаты", show_alert=True
        )
        return

    try:
        result = await activate_subscription(
            telegram_id=tg_id,
            plan_key=plan_key,
            tg_username=callback.from_user.username,
            payment_id=payment.id,
        )
        await crud.update_payment_status(payment.id, status="paid")
    except Exception as exc:
        logger.exception("bonus_failed")
        await callback.answer(
            "Активация задерживается. Повторная попытка пройдёт автоматически.", show_alert=True
        )
        return

    await callback.message.edit_text(  # type: ignore[union-attr]
        format_activation_message(result),
        reply_markup=main_menu_kb(),
        parse_mode="HTML",
    )
    await callback.answer(f"✅ Списано {price_rub} бонусов")


# ═══════════════════════════════════════════════════════════════
#  TELEGRAM STARS PAYMENT
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("pay:stars:"))
async def pay_with_stars(callback: CallbackQuery) -> None:
    """Initiate Telegram Stars payment."""
    parts = callback.data.split(":")  # type: ignore[union-attr]
    action = parts[2]
    plan_key = parts[3]

    if plan_key not in PLANS and plan_key not in TRAFFIC_PACKS:
        await callback.answer("❌ Неизвестный тариф", show_alert=True)
        return

    plan = checkout_product(plan_key)

    try:
        payment = await create_checkout_payment(
            telegram_id=callback.from_user.id,
            plan_key=plan_key,
            method="stars",
            amount=plan["stars"],
            currency="XTR",
        )
    except TrafficUnavailable as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    await callback.message.answer_invoice(  # type: ignore[union-attr]
        title=f"💎VelTon — {plan['name']}",
        #title=f"VelTon VPN",
        description=(
            "Дополнительный трафик без продления подписки." if plan_key in TRAFFIC_PACKS else
            f"Подписка VelTon на {plan['name']}.\n"
            f"500 GB/мес, VLESS + VMess + Shadowsocks.\n"
            f"До {DEVICE_LIMIT} устройств."
        ),
        payload=f"{payment.id}:{action}:{plan_key}",
        currency="XTR",
        prices=[LabeledPrice(label=f"VPN {plan['name']}", amount=plan["stars"])],
        provider_token="",
    )
    await callback.answer()


@router.pre_checkout_query()
async def process_pre_checkout(pre_checkout_query: PreCheckoutQuery) -> None:
    """Match the server invoice before Telegram charges the buyer."""
    query = pre_checkout_query
    parts = query.invoice_payload.split(":")
    payment = None
    if len(parts) == 3 and parts[0].isascii() and parts[0].isdigit() and len(parts[0]) <= 18:
        payment = await crud.get_payment_by_id(int(parts[0]))
    ok = bool(payment and payment.status == "pending" and payment.method == "stars"
              and payment.telegram_id == query.from_user.id and payment.plan_key == parts[2]
              and payment.currency == query.currency == "XTR" and payment.amount == query.total_amount)
    if ok and payment.plan_key.startswith("traffic"):
        async with crud.async_session() as db:
            order = await db.get(TrafficOrder, payment.id)
            ok = bool(order and await traffic_subscription(db, payment.telegram_id, order.subscription_id))
    if ok:
        await query.answer(ok=True)
    else:
        await query.answer(ok=False, error_message="Счёт недействителен. Открой профиль и создай новый.")


@router.message(F.successful_payment)
async def process_stars_payment(message: Message) -> None:
    """Handle successful Telegram Stars payment."""
    payment_info = message.successful_payment
    if not payment_info or not message.from_user:
        return

    payload = payment_info.invoice_payload
    parts = payload.split(":")
    if len(parts) < 3:
        logger.warning("invalid_payload")
        return
    try:
        payment_id = int(parts[0])
    except ValueError:
        logger.warning("invalid_id")
        return
    plan_key = parts[2]

    # Idempotency: never activate the same payment twice
    payment = await crud.get_payment_by_id(payment_id)
    if not payment or payment.telegram_id != message.from_user.id:
        logger.bind(payment_id=payment_id).warning("unknown_payment")
        return
    if payment.method != "stars":
        logger.bind(payment_id=payment_id).warning("wrong_method")
        return
    if payment.status == "paid":
        logger.bind(payment_id=payment_id).info("already_paid")
        return
    if payment.plan_key != plan_key or (plan_key not in PLANS and not plan_key.startswith("traffic")):
        logger.bind(payment_id=payment_id).warning("plan_mismatch")
        return
    if payment_info.currency != "XTR" or payment_info.total_amount != payment.amount:
        logger.bind(payment_id=payment_id).warning("amount_mismatch")
        return

    if not await crud.claim_payment_for_activation(
        payment_id, charge_id=payment_info.telegram_payment_charge_id
    ):
        logger.bind(payment_id=payment_id).info("already_claimed")
        return

    await _activate_vpn(
        telegram_id=message.from_user.id,
        plan_key=plan_key,
        message=message,
        tg_username=message.from_user.username,
        payment_id=payment_id,
    )

    await crud.update_payment_status(
        payment_id,
        status="paid",
        telegram_charge_id=payment_info.telegram_payment_charge_id,
    )


# ═══════════════════════════════════════════════════════════════
#  CRYPTOBOT PAYMENT
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("pay:crypto:"))
async def pay_with_crypto(callback: CallbackQuery) -> None:
    """Create CryptoBot invoice."""
    parts = callback.data.split(":")  # type: ignore[union-attr]
    action = parts[2]
    plan_key = parts[3]

    if plan_key not in PLANS and plan_key not in TRAFFIC_PACKS:
        await callback.answer("❌ Неизвестный тариф", show_alert=True)
        return

    try:
        invoice = await cryptobot.create_invoice(
            telegram_id=callback.from_user.id,
            plan_key=plan_key,
        )

        plan = checkout_product(plan_key)
        text = (
            f"💰 <b>Оплата через CryptoBot</b>\n\n"
            f"{plan['name']}\n"
            f"Сумма: <b>${plan['usd']} USDT</b>\n\n"
            f"Нажми на кнопку ниже для оплаты.\n"
            f"После оплаты нажми «✅ Проверить оплату»."
        )

        from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="💳 Оплатить",
                        url=invoice["pay_url"],
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="✅ Проверить оплату",
                        callback_data=f"check_crypto:{action}:{plan_key}:{invoice['invoice_id']}:{invoice['payment_id']}",
                    )
                ],
                [InlineKeyboardButton(text="◀️ Назад", callback_data=f"plan:{action}:{plan_key}")],
            ]
        )

        await callback.message.edit_text(  # type: ignore[union-attr]
            text, reply_markup=kb, parse_mode="HTML"
        )
    except TrafficUnavailable as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    except Exception as e:
        logger.error("invoice_failed")
        await callback.answer("❌ Ошибка создания инвойса. Попробуй позже.", show_alert=True)

    await callback.answer()


@router.callback_query(F.data.startswith("check_crypto:"))
async def check_crypto_payment(callback: CallbackQuery) -> None:
    """Check if CryptoBot invoice is paid."""
    parts = (callback.data or "").split(":")
    if len(parts) < 5:
        await callback.answer("❌ Некорректный платёж", show_alert=True)
        return

    plan_key = parts[2]
    invoice_id = parts[3]
    try:
        payment_id = int(parts[4])
    except ValueError:
        await callback.answer("❌ Некорректный платёж", show_alert=True)
        return

    # Idempotency: don't grant the same order twice on repeated button clicks
    payment = await crud.get_payment_by_id(payment_id)
    if not payment or payment.telegram_id != callback.from_user.id:
        await callback.answer("❌ Платёж не найден", show_alert=True)
        return
    if payment.method != "cryptobot":
        await callback.answer("❌ Неверный способ оплаты", show_alert=True)
        return
    if payment.status == "paid":
        await callback.answer("✅ Оплата уже подтверждена", show_alert=True)
        return
    if payment.plan_key != plan_key or (plan_key not in PLANS and not plan_key.startswith("traffic")):
        await callback.answer("❌ Платёж не соответствует тарифу", show_alert=True)
        return
    if not payment.external_id or str(payment.external_id) != str(invoice_id):
        await callback.answer("❌ Счёт не соответствует платежу", show_alert=True)
        return

    try:
        invoice = await cryptobot.check_invoice(str(payment.external_id))
        if invoice.get("status") != "paid":
            await callback.answer(
                "⏳ Оплата ещё не получена. Попробуй через минуту.",
                show_alert=True,
            )
            return

        if not invoice_matches_payment(payment, invoice):
            logger.bind(payment_id=payment.id).error("invoice_mismatch")
            await callback.answer(
                "❌ Данные платежа не совпадают. Обратись в поддержку.",
                show_alert=True,
            )
            return

        if not await crud.claim_payment_for_activation(payment_id):
            latest = await crud.get_payment_by_id(payment_id)
            if latest and latest.status == "paid":
                await callback.answer("✅ Оплата уже подтверждена", show_alert=True)
            else:
                await callback.answer("⏳ Платёж уже обрабатывается.", show_alert=True)
            return

        await _activate_vpn(
            telegram_id=callback.from_user.id,
            plan_key=plan_key,
            message=callback.message,  # type: ignore[arg-type]
            tg_username=callback.from_user.username,
            payment_id=payment_id,
        )

        await crud.update_payment_status(payment_id, status="paid")
        await callback.answer("✅ Оплата подтверждена!", show_alert=True)
    except Exception as e:
        logger.error("check_failed")
        await callback.answer("❌ Ошибка проверки. Попробуй позже.", show_alert=True)


# ═══════════════════════════════════════════════════════════════
#  RUB PAYMENT (Platega / SBP)
# ═══════════════════════════════════════════════════════════════

async def _start_rub_payment(
    callback: CallbackQuery,
    action: str,
    plan_key: str,
    use_bonus: bool = False,
) -> None:
    """Create an SBP payment link via Platega (optionally discounted by bonuses)."""
    if plan_key not in PLANS and plan_key not in TRAFFIC_PACKS:
        await callback.answer("❌ Неизвестный тариф", show_alert=True)
        return

    if not platega.enabled:
        await callback.answer(
            "💳 Оплата рублями временно недоступна.\n"
            "Используй Telegram Stars или CryptoBot.",
            show_alert=True,
        )
        return

    plan = checkout_product(plan_key)
    try:
        result = await platega.create_payment(
            telegram_id=callback.from_user.id,
            plan_key=plan_key,
            tg_username=callback.from_user.username,
            use_bonus=use_bonus,
        )
    except TrafficUnavailable as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    except Exception as exc:
        logger.error("create_failed")
        await callback.answer(
            "❌ Не удалось создать платёж. Попробуй позже или выбери Stars / CryptoBot.",
            show_alert=True,
        )
        return

    discount_line = (
        f"Списано бонусов: <b>{result['bonus_spent']} б.</b>\n"
        if result.get("bonus_spent")
        else ""
    )
    text = (
        "💳 <b>Оплата через СБП</b>\n\n"
        f"{plan['name']}\n"
        f"{discount_line}"
        f"Сумма к оплате: <b>{result['amount']} ₽</b>\n\n"
        "Нажми «Перейти к оплате» — откроется страница с QR-кодом "
        "или ссылкой для банковского приложения.\n\n"
        "После оплаты бот пришлёт подтверждение."
    )
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"💳 Перейти к оплате {result['amount']} ₽",
                    url=result["pay_url"],
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔄 Проверить оплату",
                    callback_data=f"check_rub:{result['payment_id']}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="◀️ Назад",
                    callback_data=f"plan:{action}:{plan_key}",
                )
            ],
        ]
    )
    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=keyboard, parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data.startswith("pay:rub:"))
async def pay_with_rub(callback: CallbackQuery) -> None:
    """Create an SBP payment link via Platega."""
    parts = callback.data.split(":")  # type: ignore[union-attr]
    if len(parts) < 4:
        await callback.answer("❌ Неизвестный тариф", show_alert=True)
        return
    await _start_rub_payment(callback, parts[2], parts[3], use_bonus=False)


@router.callback_query(F.data.startswith("pay:rub_bonus:"))
async def pay_with_rub_bonus(callback: CallbackQuery) -> None:
    """Create an SBP payment link via Platega with bonus discount."""
    parts = callback.data.split(":")  # type: ignore[union-attr]
    if len(parts) < 4:
        await callback.answer("❌ Неизвестный тариф", show_alert=True)
        return
    await _start_rub_payment(callback, parts[2], parts[3], use_bonus=True)


@router.callback_query(F.data.startswith("check_rub:"))
async def check_rub_payment(callback: CallbackQuery) -> None:
    """Check an SBP payment manually if the callback was delayed."""
    parts = callback.data.split(":")  # type: ignore[union-attr]
    if len(parts) < 2:
        await callback.answer("❌ Некорректный платёж", show_alert=True)
        return

    try:
        payment_id = int(parts[1])
    except ValueError:
        await callback.answer("❌ Некорректный платёж", show_alert=True)
        return

    payment = await crud.get_payment_by_id(payment_id)
    if not payment or payment.telegram_id != callback.from_user.id:
        await callback.answer("❌ Платёж не найден", show_alert=True)
        return

    if payment.status == "paid":
        await callback.answer("✅ Заказ уже выполнен", show_alert=True)
        return

    transaction_id = payment.external_id
    if not transaction_id:
        await callback.answer("❌ У платежа нет ID транзакции", show_alert=True)
        return

    try:
        data = await platega.get_transaction(transaction_id)
        status = str(data.get("status") or "").upper()

        if status == "CONFIRMED":
            if not transaction_matches_payment(payment, data):
                logger.bind(payment_id=payment.id).error("transaction_mismatch")
                await callback.answer(
                    "❌ Данные платежа не совпадают. Обратись в поддержку.",
                    show_alert=True,
                )
                return

            await platega.apply_status(payment.id, status, transaction_id)
            await callback.message.edit_text(  # type: ignore[union-attr]
                "✅ <b>Оплата получена!</b>\n\n"
                "Проверь изменения в профиле.",
                reply_markup=main_menu_kb(),
                parse_mode="HTML",
            )
            await callback.answer("Оплата подтверждена", show_alert=True)
            return

        if status in ("CANCELED", "EXPIRED", "FAILED"):
            await crud.update_payment_status(payment.id, status="canceled")
            await callback.answer(
                "❌ Платёж отменён или истёк. Попробуй создать новый.",
                show_alert=True,
            )
            return

        await callback.answer(
            "⏳ Оплата ещё не поступила. Подожди немного и проверь снова.",
            show_alert=True,
        )
    except Exception as exc:
        logger.error("check_failed")
        await callback.answer(
            "❌ Не удалось проверить платёж. Попробуй позже.",
            show_alert=True,
        )


# ═══════════════════════════════════════════════════════════════
#  PROMO CODE ACTIVATION
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "promo_activate")
async def promo_activate_start(callback: CallbackQuery, state: FSMContext) -> None:
    """Start promo code activation flow."""
    await state.set_state(PromoState.waiting_code)
    await callback.message.edit_text(  # type: ignore[union-attr]
        "🎟 <b>Активация промокода</b>\n\n"
        "Введи промокод:\n\n"
        "Для отмены напиши /cancel",
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(Command("promo"))
async def cmd_promo(message: Message, state: FSMContext) -> None:
    """Shortcut /promo command."""
    await state.set_state(PromoState.waiting_code)
    await message.answer(
        "🎟 <b>Активация промокода</b>\n\n"
        "Введи промокод:\n\n"
        "Для отмены напиши /cancel",
        parse_mode="HTML",
    )


@router.message(PromoState.waiting_code)
async def promo_activate_code(message: Message, state: FSMContext) -> None:
    """Process promo code input."""
    if not message.from_user or not message.text:
        return

    if message.text.strip() == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.", reply_markup=main_menu_kb())
        return

    code = message.text.strip().upper()
    await state.clear()

    try:
        result = await redeem_promo(code, message.from_user.id, message.from_user.username)
    except PromoError as exc:
        await message.answer(f"❌ {exc}", reply_markup=main_menu_kb())
        return
    except Exception:
        logger.exception("promo_failed")
        await message.answer(
            "❌ Не удалось активировать промокод. Обратитесь в поддержку @sidneyvpn.",
            reply_markup=main_menu_kb(),
        )
        return

    if result.plan_key != "promo":
        text = format_activation_message(result)
    else:
        text = (
            f"🎉 <b>Промокод активирован!</b>\n\n"
            f"📅 Добавлено дней: {result.days}\n"
            f"📊 Трафик: +{format_bytes(result.traffic_bytes)}"
        )
        if result.created:
            text += (
                f"\n\n🔗 Ссылка подписки:\n<code>{result.subscription_url}</code>\n\n"
                "📱 Отправь /howto для инструкции по подключению."
            )
    await message.answer(text, parse_mode="HTML", reply_markup=main_menu_kb())


# ═══════════════════════════════════════════════════════════════
#  VPN ACTIVATION (shared logic)
# ═══════════════════════════════════════════════════════════════

async def _activate_vpn(
    telegram_id: int,
    plan_key: str,
    message: Message,
    tg_username: str | None = None,
    payment_id: int | None = None,
) -> None:
    """Create or extend VPN user after successful payment."""
    result = await activate_subscription(telegram_id, plan_key, tg_username, payment_id)
    try:
        await message.answer(
            format_activation_message(result), parse_mode="HTML", reply_markup=main_menu_kb()
        )
    except Exception:
        logger.exception("Could not send activation confirmation")


@router.callback_query(F.data == "extend")
async def show_extend_plans(callback: CallbackQuery) -> None:
    """Show plans for subscription extension."""
    sub = await crud.get_active_subscription(callback.from_user.id)
    if not sub:
        await callback.answer("У тебя нет активной подписки. Сначала купи!", show_alert=True)
        return

    text = (
        "🔄 <b>Продление подписки</b>\n\n"
        f"Текущий тариф: {get_plan_name(sub.plan_key)}\n"
        f"Действует до: {sub.expires_at.strftime('%d.%m.%Y') if sub.expires_at else '—'}\n\n"
        "Выбери тариф для продления 👇"
    )
    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=plans_kb("extend"), parse_mode="HTML"
    )
    await callback.answer()


# ═══════════════════════════════════════════════════════════════
#  MY SUBSCRIPTION
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "my_sub")
async def show_subscription(callback: CallbackQuery) -> None:
    """Show current subscription info."""
    sub = await crud.get_active_subscription(callback.from_user.id, include_limited=True)

    if not sub:
        text = (
            "📊 <b>У тебя нет активной подписки</b>\n\n"
            "Открой «Мой профиль» и выбери тариф."
        )
        await callback.message.edit_text(  # type: ignore[union-attr]
            text, reply_markup=main_menu_kb(), parse_mode="HTML"
        )
        await callback.answer()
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
        status_emoji = "🟢" if live_status == "active" else "🔴"
    except Exception:
        used = limit = remaining = "—"
        status_emoji = "⚪"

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

    await callback.message.edit_text(  # type: ignore[union-attr]
        text,
        reply_markup=subscription_kb(
            sub_url or "", can_top_up=live_status in {"active", "limited"} and bool(sub.traffic_limit_bytes)
        ),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "copy_sub_url")
async def copy_subscription_url(callback: CallbackQuery) -> None:
    """Send subscription URL as a separate copyable message."""
    sub = await crud.get_active_subscription(callback.from_user.id)
    if sub and sub.subscription_url:
        sub_url = await resolve_subscription_url(sub)
        await callback.message.answer(  # type: ignore[union-attr]
            f"🔗 Твоя ссылка подписки:\n\n<code>{sub_url}</code>\n\n"
            "Скопируй и вставь в Happ.",
            parse_mode="HTML",
        )
    await callback.answer()


@router.callback_query(F.data == "usage")
async def show_usage(callback: CallbackQuery) -> None:
    """Show detailed traffic usage."""
    sub = await crud.get_active_subscription(callback.from_user.id)
    if not sub:
        await callback.answer("Нет активной подписки", show_alert=True)
        return

    try:
        usage = await marzban.get_user_usage(sub.marzban_username)

        used = usage.get("used_traffic", 0)
        limit = usage.get("data_limit", 0)
        remaining = usage.get("remaining", 0)
        pct = (used / limit * 100) if limit > 0 else 0

        filled = int(pct / 5)
        bar = "█" * filled + "░" * (20 - filled)

        text = (
            f"📊 <b>Использование трафика</b>\n\n"
            f"[{bar}] {pct:.1f}%\n\n"
            f"📤 Использовано: <b>{format_bytes(used)}</b>\n"
            f"📦 Лимит: <b>{format_bytes(limit)}</b>\n"
            f"📥 Осталось: <b>{format_bytes(remaining)}</b>\n\n"
            f"🕐 Последняя активность: {usage.get('online_at', '—')}"
        )
    except Exception as e:
        text = f"❌ Не удалось получить данные: {e}"

    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=back_kb("my_sub"), parse_mode="HTML"
    )
    await callback.answer()


# ═══════════════════════════════════════════════════════════════
#  PROFILE
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "profile")
async def show_profile(callback: CallbackQuery) -> None:
    """Show user profile."""
    user = await crud.get_user(callback.from_user.id)
    subs = await crud.get_subscriptions(callback.from_user.id)
    payments = await crud.get_payments(callback.from_user.id)
    referrals = await crud.count_referrals(callback.from_user.id)

    active_sub = next((s for s in subs if s.status == "active"), None)
    paid_payments = [p for p in payments if p.status == "paid"]
    total_spent_stars = sum(p.amount for p in paid_payments if p.currency == "XTR")
    total_spent_usd = sum(p.amount for p in paid_payments if p.currency in ("USD", "USDT"))
    rewarded_referrals = await crud.count_rewarded_referrals(callback.from_user.id)
    bonus_balance = await crud.get_bonus_balance(callback.from_user.id)

    text = (
        f"👤 <b>Твой профиль</b>\n\n"
        f"🆔 ID: <code>{callback.from_user.id}</code>\n"
        f"👤 Имя: {callback.from_user.full_name}\n"
        f"📅 Зарегистрирован: {user.created_at.strftime('%d.%m.%Y') if user else '—'}\n\n"
        f"📊 <b>Подписки:</b>\n"
        f"   Всего: {len(subs)}\n"
        f"   Активных: {'✅ Да' if active_sub else '❌ Нет'}\n\n"
        f"💰 <b>Платежи:</b>\n"
        f"   Всего оплачено: {len(paid_payments)}\n"
        f"   Stars: ⭐{int(total_spent_stars)}\n"
        f"   USD: ${total_spent_usd:.2f}\n\n"
        f"👥 <b>Рефералы:</b> {referrals} (оплатили: {rewarded_referrals})\n"
        f"🎁 Бонусный баланс: <b>{bonus_balance} б.</b> (1 б. = 1 ₽)\n"
        f"🔗 Реф. код: <code>{user.referral_code if user else '—'}</code>"
    )

    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=back_kb(), parse_mode="HTML"
    )
    await callback.answer()


# ═══════════════════════════════════════════════════════════════
#  HOW-TO INSTRUCTIONS
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "howto")
async def show_howto(callback: CallbackQuery) -> None:
    """Show how-to platform selection."""
    text = (
        "📱 <b>Как подключить VelTon?</b>\n\n"
        "Рекомендуемый клиент — <b>Happ</b>\n\n"
        "Выбери свою платформу 👇"
    )
    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=howto_kb(), parse_mode="HTML"
    )
    await callback.answer()


HOWTO_TEXTS = {
    "ios": (
        "📱 <b>Подключение на iOS</b>\n\n"
        "1️⃣ Скачай <b>Happ</b> из App Store:\n"
        '   <a href="https://apps.apple.com/app/happ-proxy-utility/id6504287215">📥 Скачать Happ</a>\n\n'
        "2️⃣ Скопируй ссылку подписки из бота (📊 Моя подписка → 📋 Скопировать)\n\n"
        "3️⃣ Открой Happ → нажми ➕ → «Добавить из буфера обмена»\n\n"
        "4️⃣ Выбери сервер и нажми «Подключить» ▶️\n\n"
        "✅ Готово! Velton работает."
    ),
    "android": (
        "🤖 <b>Подключение на Android</b>\n\n"
        "1️⃣ Скачай <b>Happ</b> (Google Play или прямой APK):\n"
        '   • <a href="https://play.google.com/store/apps/details?id=com.happproxy">📥 Google Play</a>\n'
        '   • <a href="https://github.com/Happ-proxy/happ-android/releases/latest/download/Happ.apk">📦 Скачать Happ.apk</a>\n\n'
        "2️⃣ Скопируй ссылку подписки из бота (📊 Моя подписка → 📋 Скопировать)\n\n"
        "3️⃣ Открой Happ → нажми ➕ → «Импорт из буфера»\n\n"
        "4️⃣ Выбери сервер и нажми ▶️\n\n"
        "✅ Готово! Velton работает."
    ),
    "windows": (
        "💻 <b>Подключение на Windows</b>\n\n"
        "1️⃣ Скачай <b>Happ</b> для Windows:\n"
        '   <a href="https://github.com/Happ-proxy/happ-desktop/releases/latest/download/setup-Happ.x64.exe">📥 Скачать Happ (setup-Happ.x64.exe)</a>\n\n'
        "2️⃣ Установи и запусти приложение\n\n"
        "3️⃣ Скопируй ссылку подписки из бота\n\n"
        "4️⃣ В Happ: нажми ➕ → «Добавить подписку» → вставь ссылку\n\n"
        "5️⃣ Обнови подписку и нажми «Подключить»\n\n"
        "✅ Готово! Velton работает."
    ),
    "macos": (
        "🍎 <b>Подключение на macOS</b>\n\n"
        "1️⃣ Скачай <b>Happ</b> из App Store:\n"
        '   <a href="https://apps.apple.com/app/happ-proxy-utility/id6504287215">📥 Скачать Happ</a>\n\n'
        "2️⃣ Скопируй ссылку подписки из бота\n\n"
        "3️⃣ Открой Happ → ➕ → «Импорт из буфера»\n\n"
        "4️⃣ Нажми подключить\n\n"
        "✅ Готово! Velton работает."
    ),
}


@router.callback_query(F.data.startswith("howto:"))
async def show_howto_platform(callback: CallbackQuery) -> None:
    """Show instructions for a specific platform."""
    platform = callback.data.split(":")[1]  # type: ignore[union-attr]
    text = HOWTO_TEXTS.get(platform, "Инструкция не найдена.")
    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=back_kb("howto"), parse_mode="HTML",
        disable_web_page_preview=True,
    )
    await callback.answer()
