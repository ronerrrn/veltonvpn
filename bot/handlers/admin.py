"""VelTon VPN Bot — Admin handlers."""

import html

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot.config import PLANS, get_total_traffic_bytes, settings
from bot.database import crud
from bot.services.audit import record_admin
from bot.utils.notify import send_message
from bot.services.activation import create_grant, extend_subscription
from bot.keyboards.inline import (
    admin_advertisers_kb,
    admin_kb,
    admin_promo_kb,
    main_menu_kb,
)
from bot.services.marzban import marzban
from bot.services.referral import format_money
from bot.utils.helpers import format_bytes
from loguru import logger

router = Router(name="admin")


# ── Admin filter ─────────────────────────────────────────────

def is_admin(user_id: int) -> bool:
    return user_id in settings.admin_ids


# ── FSM States ───────────────────────────────────────────────

class BroadcastState(StatesGroup):
    waiting_message = State()


class GrantState(StatesGroup):
    waiting_user_id = State()
    waiting_plan = State()


class PromoCreateState(StatesGroup):
    waiting_code = State()
    waiting_reward_type = State()
    waiting_reward_value = State()
    waiting_max_uses = State()


class PromoDeleteState(StatesGroup):
    waiting_code = State()


class AdvertiserState(StatesGroup):
    waiting_user_id = State()


# ═══════════════════════════════════════════════════════════════
#  ADMIN PANEL
# ═══════════════════════════════════════════════════════════════

@router.message(Command("admin"))
async def cmd_admin(message: Message) -> None:
    """Admin panel command."""
    if not message.from_user or not is_admin(message.from_user.id):
        await message.answer("⛔ У тебя нет доступа к админ-панели.")
        return

    await message.answer(
        "🔧 <b>Админ-панель VelTon VPN</b>\n\nНюхай быстрее!\n\nВыбери действие 👇",
        reply_markup=admin_kb(),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "admin:back")
async def admin_back(callback: CallbackQuery) -> None:
    """Return to admin panel."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    await callback.message.edit_text(  # type: ignore[union-attr]
        "🔧 <b>Админ-панель VelTon VPN</b>\n\nВыбери действие 👇",
        reply_markup=admin_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "admin:stats")
async def admin_stats(callback: CallbackQuery) -> None:
    """Show admin statistics."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    total_users = await crud.count_users()
    active_subs = await crud.count_active_subscriptions()
    total_payments = await crud.count_payments("paid")

    try:
        sys_stats = await marzban.get_system_stats()
        marzban_info = (
            f"\n🖥 <b>Marzban:</b>\n"
            f"   Пользователей: {sys_stats.get('total_user', '—')}\n"
            f"   Активных: {sys_stats.get('users_active', '—')}\n"
            f"   Трафик ↑: {format_bytes(sys_stats.get('outgoing_bandwidth', 0))}\n"
            f"   Трафик ↓: {format_bytes(sys_stats.get('incoming_bandwidth', 0))}\n"
        )
    except Exception:
        marzban_info = "\n⚠️ Marzban недоступен\n"

    text = (
        f"📊 <b>Статистика VelTon VPN</b>\n\n"
        f"👥 Пользователей бота: <b>{total_users}</b>\n"
        f"✅ Активных подписок: <b>{active_subs}</b>\n"
        f"💰 Оплаченных платежей: <b>{total_payments}</b>\n"
        f"{marzban_info}"
    )

    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=admin_kb(), parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data == "admin:marzban")
async def admin_marzban(callback: CallbackQuery) -> None:
    """Check Marzban health."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    healthy = await marzban.health_check()

    if healthy:
        try:
            inbounds = await marzban.get_inbounds()
            inbound_list = ""
            for protocol, configs in inbounds.items():
                for cfg in configs:
                    tag = cfg.get("tag", "—")
                    inbound_list += f"   • [{protocol}] {tag}\n"
        except Exception:
            inbound_list = "   Не удалось получить\n"

        text = (
            f"🔧 <b>Marzban Status</b>\n\n"
            f"✅ Подключение: <b>OK</b>\n"
            f"🌐 URL: <code>{settings.marzban_base_url}</code>\n\n"
            f"📡 <b>Inbounds:</b>\n{inbound_list}"
        )
    else:
        text = (
            f"🔧 <b>Marzban Status</b>\n\n"
            f"❌ Подключение: <b>ОШИБКА</b>\n"
            f"🌐 URL: <code>{settings.marzban_base_url}</code>\n\n"
            f"Проверь что Marzban запущен и доступен."
        )

    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=admin_kb(), parse_mode="HTML"
    )
    await callback.answer()


# ═══════════════════════════════════════════════════════════════
#  BROADCAST
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "admin:broadcast")
async def admin_broadcast_start(callback: CallbackQuery, state: FSMContext) -> None:
    """Start broadcast flow."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    await state.set_state(BroadcastState.waiting_message)
    await callback.message.edit_text(  # type: ignore[union-attr]
        "📣 <b>Рассылка</b>\n\n"
        "Отправь мне сообщение для рассылки всем пользователям.\n"
        "Поддерживается текст, фото, видео.\n\n"
        "Для отмены напиши /cancel",
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(BroadcastState.waiting_message)
async def admin_broadcast_send(message: Message, state: FSMContext) -> None:
    """Send broadcast to all users."""
    if not message.from_user or not is_admin(message.from_user.id):
        return

    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Рассылка отменена.", reply_markup=main_menu_kb())
        return

    await state.clear()
    users = await crud.get_all_users()
    sent = 0
    failed = 0

    status_msg = await message.answer(f"📣 Рассылка: 0/{len(users)} ...")

    for user in users:
        try:
            await message.copy_to(user.telegram_id)
            sent += 1
        except Exception:
            failed += 1

        if (sent + failed) % 20 == 0:
            try:
                await status_msg.edit_text(
                    f"📣 Рассылка: {sent + failed}/{len(users)} ...\n"
                    f"✅ {sent} | ❌ {failed}"
                )
            except Exception:
                pass

    await record_admin(message.from_user.id, "Рассылка", f"{sent} из {len(users)}")
    await status_msg.edit_text(
        f"📣 <b>Рассылка завершена!</b>\n\n"
        f"👥 Всего: {len(users)}\n"
        f"✅ Отправлено: {sent}\n"
        f"❌ Ошибки: {failed}",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
#  GRANT FREE SUBSCRIPTION
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "admin:grant")
async def admin_grant_start(callback: CallbackQuery, state: FSMContext) -> None:
    """Start granting a free subscription."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    await state.set_state(GrantState.waiting_user_id)
    await callback.message.edit_text(  # type: ignore[union-attr]
        "🎁 <b>Выдача подписки</b>\n\n"
        "Отправь Telegram ID пользователя.\n"
        "Для отмены напиши /cancel",
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(GrantState.waiting_user_id)
async def admin_grant_user_id(message: Message, state: FSMContext) -> None:
    """Receive user ID for granting."""
    if not message.from_user or not is_admin(message.from_user.id):
        return

    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.", reply_markup=main_menu_kb())
        return

    try:
        target_id = int(message.text.strip())  # type: ignore[arg-type]
    except (ValueError, TypeError):
        await message.answer("❌ Введи корректный Telegram ID (числом).")
        return

    await state.update_data(target_id=target_id)
    await state.set_state(GrantState.waiting_plan)

    plans_text = "\n".join(
        f"  <code>{key}</code> — {p['name']} ({p['days']}д)"
        for key, p in PLANS.items()
    )
    await message.answer(
        f"🎁 Пользователь: <code>{target_id}</code>\n\n"
        f"Выбери тариф (напиши код):\n{plans_text}\n\n"
        f"Для отмены: /cancel",
        parse_mode="HTML",
    )


@router.message(GrantState.waiting_plan)
async def admin_grant_plan(message: Message, state: FSMContext) -> None:
    """Grant subscription for selected plan."""
    if not message.from_user or not is_admin(message.from_user.id):
        return

    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.", reply_markup=main_menu_kb())
        return

    plan_key = message.text.strip().lower()  # type: ignore[union-attr]
    if plan_key not in PLANS:
        await message.answer("❌ Неизвестный тариф. Попробуй ещё.")
        return

    data = await state.get_data()
    target_id = data["target_id"]
    plan = PLANS[plan_key]
    await state.clear()

    try:
        # Get target user's TG username if known
        target_user = await crud.get_user(target_id)
        tg_username = target_user.username if target_user else None

        total_traffic = get_total_traffic_bytes(plan_key)

        existing = await crud.get_active_subscription(target_id)
        if existing:
            await extend_subscription(existing, plan["days"], total_traffic, plan_key)
            action_text = "продлена"
        else:
            display_name = f"VelTonVPN - @{tg_username}" if tg_username else "VelTonVPN"
            await create_grant(
                target_id, plan_key, plan["days"], total_traffic, tg_username, display_name
            )
            await crud.create_payment(
                telegram_id=target_id,
                plan_key=plan_key,
                method="admin_grant",
                amount=0,
                currency="FREE",
            )
            action_text = "создана"

        await record_admin(message.from_user.id, "Подписка", f"{target_id} · {plan_key}")

        await message.answer(
            f"✅ Подписка {action_text}!\n\n"
            f"👤 User: <code>{target_id}</code>\n"
            f"📦 Тариф: {plan['name']}\n"
            f"📅 Дней: {plan['days']}",
            parse_mode="HTML",
            reply_markup=admin_kb(),
        )

        # Notify user
        try:
            sub = await crud.get_active_subscription(target_id)
            await message.bot.send_message(  # type: ignore[union-attr]
                target_id,
                f"🎁 <b>Вам выдана подписка VelTon VPN!</b>\n\n"
                f"{plan['emoji']} Тариф: {plan['name']}\n"
                f"📅 Дней: {plan['days']}\n\n"
                f"🔗 Ссылка подписки:\n"
                f"<code>{sub.subscription_url if sub else '—'}</code>\n\n"
                f"📱 Используй /howto для инструкций.",
                parse_mode="HTML",
            )
        except Exception:
            pass

    except Exception as e:
        logger.error(f"Grant error: {e}")
        await message.answer(f"❌ Ошибка: {e}", reply_markup=admin_kb())


# ═══════════════════════════════════════════════════════════════
#  ADVERTISERS (50% REVENUE SHARE)
# ═══════════════════════════════════════════════════════════════

async def _advertisers_overview() -> str:
    advertisers = await crud.get_advertisers()
    if not advertisers:
        return "📣 <b>Рекламодатели</b>\n\nПока никого нет."

    lines = [f"📣 <b>Рекламодатели</b> ({len(advertisers)}):", ""]
    for advertiser in advertisers:
        totals = await crud.get_advertiser_totals(advertiser.telegram_id)
        payers = await crud.count_advertiser_payers(advertiser.telegram_id)
        name = f"@{advertiser.username}" if advertiser.username else (
            advertiser.first_name or str(advertiser.telegram_id)
        )
        if totals:
            money = ", ".join(
                format_money(total, currency)
                for currency, total in sorted(totals.items())
            )
        else:
            money = "0"
        lines.append(
            f"• {name} (<code>{advertiser.telegram_id}</code>) — "
            f"{payers} чел., {money}"
        )
    return "\n".join(lines)


@router.callback_query(F.data == "admin:advertisers")
async def admin_advertisers_menu(callback: CallbackQuery) -> None:
    """Advertiser program management menu."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    advertisers = await crud.get_advertisers()
    await callback.message.edit_text(  # type: ignore[union-attr]
        "📣 <b>Рекламодатели — 50% с оплат</b>\n\n"
        "Рекламодатель получает 50% от каждой оплаты приглашённых им "
        "пользователей (вместо бонусных дней).\n\n"
        f"Сейчас включено: <b>{len(advertisers)}</b>\n\n"
        "Включи программу по Telegram ID 👇",
        reply_markup=admin_advertisers_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.in_({"admin:adv_add", "admin:adv_remove"}))
async def admin_advertiser_toggle_start(
    callback: CallbackQuery, state: FSMContext
) -> None:
    """Ask for the Telegram ID to enable/disable the advertiser program."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    mode = "add" if callback.data == "admin:adv_add" else "remove"
    await state.set_state(AdvertiserState.waiting_user_id)
    await state.update_data(mode=mode)

    action = "включить" if mode == "add" else "отключить"
    await callback.message.edit_text(  # type: ignore[union-attr]
        f"📣 <b>Рекламодатели</b>\n\n"
        f"Отправь Telegram ID или <code>@username</code> пользователя, которому нужно {action} "
        f"программу 50%.\n\n"
        f"Для отмены напиши /cancel",
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(AdvertiserState.waiting_user_id)
async def admin_advertiser_toggle_apply(
    message: Message, state: FSMContext
) -> None:
    """Apply advertiser status to the given Telegram ID or @username."""
    if not message.from_user or not is_admin(message.from_user.id):
        return

    raw = (message.text or "").strip()
    if raw == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.", reply_markup=admin_kb())
        return

    if not raw:
        await message.answer("❌ Введи Telegram ID или @username.")
        return

    user = await crud.resolve_user(raw)
    data = await state.get_data()
    enabled = data.get("mode") == "add"
    await state.clear()

    if not user:
        await message.answer(
            f"❌ Пользователь <code>{html.escape(raw)}</code> не найден. "
            f"Он должен сначала нажать /start в боте.",
            parse_mode="HTML",
            reply_markup=admin_advertisers_kb(),
        )
        return

    target_id = user.telegram_id
    await crud.set_advertiser(target_id, enabled)
    await record_admin(message.from_user.id, "Рекламодатель", f"{target_id} · {enabled}")

    if enabled:
        try:
            await message.bot.send_message(  # type: ignore[union-attr]
                target_id,
                "💼 <b>Тебе включена партнёрская программа VelTon!</b>\n\n"
                "Ты получаешь <b>50%</b> с каждой оплаты приглашённых "
                "по твоей ссылке пользователей.\n\n"
                "Ссылка и статистика — в разделе «👥 Реферальная».",
                parse_mode="HTML",
            )
        except Exception:
            pass

    label = f"@{user.username}" if user.username else f"<code>{target_id}</code>"
    action = "включена" if enabled else "отключена"
    await message.answer(
        f"✅ Программа 50% {action} для {label} (<code>{target_id}</code>).",
        parse_mode="HTML",
        reply_markup=admin_advertisers_kb(),
    )


@router.callback_query(F.data == "admin:adv_list")
async def admin_advertisers_list(callback: CallbackQuery) -> None:
    """Show advertisers and their earnings."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    await callback.message.edit_text(  # type: ignore[union-attr]
        await _advertisers_overview(),
        reply_markup=admin_advertisers_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(Command("advertiser"))
async def cmd_advertiser(message: Message) -> None:
    """Quick toggle: /advertiser <telegram_id> or list without args."""
    if not message.from_user or not is_admin(message.from_user.id):
        return

    parts = (message.text or "").split()
    if len(parts) < 2:
        await message.answer(
            await _advertisers_overview(),
            reply_markup=admin_advertisers_kb(),
            parse_mode="HTML",
        )
        return

    user = await crud.resolve_user(parts[1])
    if not user:
        await message.answer(
            f"❌ Пользователь <code>{html.escape(parts[1])}</code> не найден. "
            "Он должен сначала нажать /start в боте.",
            parse_mode="HTML",
        )
        return

    target_id = user.telegram_id
    enabled = not bool(user.is_advertiser)
    await crud.set_advertiser(target_id, enabled)
    await record_admin(message.from_user.id, "Рекламодатель", f"{target_id} · {enabled}")
    label = f"@{user.username}" if user.username else f"<code>{target_id}</code>"
    action = "включена" if enabled else "отключена"
    await message.answer(
        f"✅ Программа 50% {action} для {label} (<code>{target_id}</code>).",
        parse_mode="HTML",
        reply_markup=admin_kb(),
    )


# ═══════════════════════════════════════════════════════════════
#  ADVERTISER PAYOUTS (WITHDRAWAL REQUESTS)
# ═══════════════════════════════════════════════════════════════

PAYOUT_STATUS_LABELS = {
    "pending": "⏳ В обработке",
    "paid": "✅ Выплачено",
    "rejected": "❌ Отклонено",
}


def _format_payout(payout, show_requisites: bool = True) -> str:
    created = (
        payout.created_at.strftime("%d.%m.%Y %H:%M")
        if payout.created_at
        else "—"
    )
    lines = [
        f"<b>#{payout.id}</b> — <code>{payout.advertiser_telegram_id}</code>",
        f"  {format_money(payout.amount, payout.currency)} • {created}",
    ]
    if show_requisites:
        requisites = html.escape(payout.requisites or "—")
        lines.append(f"  Реквизиты: <code>{requisites}</code>")
    return "\n".join(lines)


async def _pending_payouts_view():
    """Return (text, keyboard) for pending advertiser payouts."""
    payouts = await crud.get_pending_advertiser_payouts(limit=20)
    keyboard = admin_advertisers_kb()

    if not payouts:
        return (
            "💸 <b>Заявки на выплату</b>\n\n"
            "Новых заявок нет.",
            keyboard,
        )

    lines = ["💸 <b>Заявки на выплату</b>", ""]
    rows = []
    for payout in payouts:
        lines.append(_format_payout(payout))
        lines.append("")
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"✅ #{payout.id} Выплачено",
                    callback_data=f"admin:adv_pay:{payout.id}:paid",
                ),
                InlineKeyboardButton(
                    text=f"❌ #{payout.id}",
                    callback_data=f"admin:adv_pay:{payout.id}:rejected",
                ),
            ]
        )
    rows.append(
        [InlineKeyboardButton(text="◀️ Назад", callback_data="admin:advertisers")]
    )

    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "admin:adv_payouts")
async def admin_advertiser_payouts(callback: CallbackQuery) -> None:
    """List pending payout requests with approve/reject buttons."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    text, keyboard = await _pending_payouts_view()
    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=keyboard, parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:adv_pay:"))
async def admin_advertiser_payout_action(callback: CallbackQuery) -> None:
    """Mark a payout as paid or rejected and notify the advertiser."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return

    try:
        payout_id = int(parts[2])
    except ValueError:
        await callback.answer("Некорректная заявка", show_alert=True)
        return

    action = parts[3]
    if action not in {"paid", "rejected"}:
        await callback.answer("Некорректное действие", show_alert=True)
        return
    status = action

    payout = await crud.get_advertiser_payout(payout_id)
    if not payout:
        await callback.answer("Заявка не найдена", show_alert=True)
        return

    updated = await crud.set_advertiser_payout_status(
        payout_id,
        status,
        admin_id=callback.from_user.id,
    )
    if updated:
        await record_admin(callback.from_user.id, "Выплата партнёру", f"#{payout_id} · {status}")
    if not updated:
        await callback.answer(
            "Заявка уже обработана или не в статусе «в обработке»",
            show_alert=True,
        )
        text, keyboard = await _pending_payouts_view()
        await callback.message.edit_text(  # type: ignore[union-attr]
            text, reply_markup=keyboard, parse_mode="HTML"
        )
        return

    amount = format_money(payout.amount, payout.currency)
    if status == "paid":
        advertiser_text = (
            "✅ <b>Выплата выполнена</b>\n\n"
            f"Заявка <b>#{payout_id}</b> на сумму <b>{amount}</b> выплачена.\n"
            "Спасибо за сотрудничество!"
        )
    else:
        advertiser_text = (
            "❌ <b>Заявка на выплату отклонена</b>\n\n"
            f"Заявка <b>#{payout_id}</b> на сумму <b>{amount}</b> отклонена.\n"
            "Если это ошибка — свяжись с поддержкой."
        )

    if callback.bot:
        try:
            await callback.bot.send_message(
                payout.advertiser_telegram_id,
                advertiser_text,
                parse_mode="HTML",
            )
        except Exception:
            pass

    logger.info(
        f"Advertiser payout {status}: id={payout_id} "
        f"advertiser={payout.advertiser_telegram_id} by={callback.from_user.id}"
    )

    text, keyboard = await _pending_payouts_view()
    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=keyboard, parse_mode="HTML"
    )
    await callback.answer("✅ Готово" if status == "paid" else "❌ Отклонено")


@router.callback_query(F.data == "admin:adv_payout_history")
async def admin_advertiser_payout_history(callback: CallbackQuery) -> None:
    """Show all advertiser payouts."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    payouts = await crud.get_all_advertiser_payouts(limit=50)
    if not payouts:
        text = "📜 <b>История выплат</b>\n\nВыплат пока не было."
    else:
        lines = [f"📜 <b>История выплат</b> ({len(payouts)}):", ""]
        for payout in payouts:
            status = PAYOUT_STATUS_LABELS.get(payout.status, payout.status)
            pay_date = (
                payout.paid_at.strftime("%d.%m.%Y")
                if payout.paid_at
                else "—"
            )
            lines.append(
                f"{status} — <b>#{payout.id}</b> "
                f"<code>{payout.advertiser_telegram_id}</code>\n"
                f"  {format_money(payout.amount, payout.currency)} • "
                f"создана {payout.created_at.strftime('%d.%m.%Y') if payout.created_at else '—'}"
                f" • выплачена {pay_date}"
            )
        text = "\n".join(lines)

    await callback.message.edit_text(  # type: ignore[union-attr]
        text,
        reply_markup=admin_advertisers_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


# ═══════════════════════════════════════════════════════════════
#  USER BONUS WITHDRAWALS (>= 3000 bonuses)
# ═══════════════════════════════════════════════════════════════

def _format_bonus_withdrawal(w) -> str:
    created = w.created_at.strftime("%d.%m.%Y %H:%M") if w.created_at else "—"
    requisites = html.escape(w.requisites or "—")
    return (
        f"<b>#{w.id}</b> — <code>{w.telegram_id}</code>\n"
        f"  {w.amount} б. ({w.amount} ₽) • {created}\n"
        f"  Реквизиты: <code>{requisites}</code>"
    )


async def _pending_bonus_withdrawals_view():
    withdrawals = await crud.get_pending_bonus_withdrawals(limit=20)
    if not withdrawals:
        return (
            "🎁 <b>Заявки на вывод бонусов</b>\n\n"
            "Ожидающих заявок нет.",
            InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="📜 История выводов", callback_data="admin:bonus_history")],
                    [InlineKeyboardButton(text="◀️ Назад", callback_data="admin:back")],
                ]
            ),
        )

    lines = ["🎁 <b>Заявки на вывод бонусов</b>", ""]
    buttons = []
    for w in withdrawals:
        lines.append(_format_bonus_withdrawal(w))
        lines.append("")
        buttons.append([
            InlineKeyboardButton(
                text=f"✅ #{w.id} Выплачено",
                callback_data=f"admin:bonus_pay:{w.id}:paid",
            ),
            InlineKeyboardButton(
                text=f"❌ #{w.id} Отклонить",
                callback_data=f"admin:bonus_pay:{w.id}:rejected",
            ),
        ])

    buttons.append([InlineKeyboardButton(text="📜 История выводов", callback_data="admin:bonus_history")])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="admin:back")])
    return "\n".join(lines).strip(), InlineKeyboardMarkup(inline_keyboard=buttons)


@router.callback_query(F.data == "admin:bonus_withdrawals")
async def admin_bonus_withdrawals(callback: CallbackQuery) -> None:
    """List pending bonus withdrawals."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    text, keyboard = await _pending_bonus_withdrawals_view()
    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=keyboard, parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:bonus_pay:"))
async def admin_bonus_withdrawal_action(callback: CallbackQuery) -> None:
    """Approve or reject a user's bonus withdrawal request."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    parts = (callback.data or "").split(":")
    if len(parts) < 4:
        await callback.answer("❌ Неверный формат", show_alert=True)
        return

    try:
        withdrawal_id = int(parts[2])
    except ValueError:
        await callback.answer("❌ Неверный ID", show_alert=True)
        return

    status = parts[3]
    if status not in ("paid", "rejected"):
        await callback.answer("❌ Неверный статус", show_alert=True)
        return

    updated = await crud.set_bonus_withdrawal_status(
        withdrawal_id, status, admin_id=callback.from_user.id
    )
    if updated:
        await record_admin(callback.from_user.id, "Вывод бонусов", f"#{withdrawal_id} · {status}")
    if not updated:
        await callback.answer("Заявка уже обработана или не найдена", show_alert=True)
    else:
        if status == "paid":
            user_text = (
                "✅ <b>Выплата бонусов выполнена</b>\n\n"
                f"Заявка <b>#{withdrawal_id}</b> на сумму <b>{updated.amount} ₽</b> выплачена."
            )
        else:
            user_text = (
                "❌ <b>Заявка на вывод бонусов отклонена</b>\n\n"
                f"Заявка <b>#{withdrawal_id}</b> на сумму <b>{updated.amount} б.</b> отклонена.\n"
                "Бонусы возвращены на твой баланс."
            )
        await send_message(updated.telegram_id, user_text)
        logger.info(
            f"Bonus withdrawal {status}: id={withdrawal_id} "
            f"user={updated.telegram_id} by={callback.from_user.id}"
        )
        await callback.answer("✅ Выплачено" if status == "paid" else "❌ Отклонено (бонусы возвращены)")

    text, keyboard = await _pending_bonus_withdrawals_view()
    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=keyboard, parse_mode="HTML"
    )


@router.callback_query(F.data == "admin:bonus_history")
async def admin_bonus_withdrawal_history(callback: CallbackQuery) -> None:
    """Show recent user bonus withdrawals."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    withdrawals = await crud.get_all_bonus_withdrawals(limit=30)
    if not withdrawals:
        text = "📜 <b>История выводов бонусов</b>\n\nЗаявок пока не было."
    else:
        lines = [f"📜 <b>История выводов бонусов</b> ({len(withdrawals)}):", ""]
        for w in withdrawals:
            status = PAYOUT_STATUS_LABELS.get(w.status, w.status)
            dt = w.created_at.strftime("%d.%m.%Y") if w.created_at else "—"
            lines.append(f"{status} — <b>#{w.id}</b> <code>{w.telegram_id}</code>: {w.amount} ₽ ({dt})")
        text = "\n".join(lines)

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="◀️ К заявкам", callback_data="admin:bonus_withdrawals")],
            [InlineKeyboardButton(text="◀️ Админ-меню", callback_data="admin:back")],
        ]
    )
    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=keyboard, parse_mode="HTML"
    )
    await callback.answer()


@router.message(Command("bonus"))
async def cmd_bonus(message: Message) -> None:
    """Admin command: /bonus <telegram_id> [amount] to view, credit, or deduct bonuses."""
    if not message.from_user or not is_admin(message.from_user.id):
        return

    parts = (message.text or "").split()
    if len(parts) < 2:
        await message.answer(
            "🎁 <b>Управление бонусами</b>\n\n"
            "• <code>/bonus &lt;id или @username&gt;</code> — проверить баланс\n"
            "• <code>/bonus &lt;id или @username&gt; &lt;сумма&gt;</code> — начислить или списать (например <code>500</code> или <code>-500</code>)",
            parse_mode="HTML",
        )
        return

    user = await crud.resolve_user(parts[1])
    if not user:
        await message.answer(
            f"❌ Пользователь <code>{html.escape(parts[1])}</code> не найден.",
            parse_mode="HTML",
        )
        return
    target_id = user.telegram_id

    if len(parts) == 2:
        balance = await crud.get_bonus_balance(target_id)
        await message.answer(
            f"🎁 Баланс пользователя <code>{target_id}</code>: <b>{balance} б.</b> ({balance} ₽)",
            parse_mode="HTML",
        )
        return

    try:
        amount = int(parts[2])
    except ValueError:
        await message.answer("❌ Сумма должна быть целым числом (например <code>500</code> или <code>-500</code>).", parse_mode="HTML")
        return

    if amount == 0:
        await message.answer("❌ Сумма не может быть 0.")
        return

    if amount > 0:
        await crud.add_bonus_balance(target_id, amount)
        action_text = f"Начислено <b>+{amount} б.</b>"
    else:
        ok = await crud.spend_bonus_balance(target_id, abs(amount))
        if not ok:
            balance = await crud.get_bonus_balance(target_id)
            await message.answer(
                f"❌ Недостаточно бонусов для списания (текущий баланс: <b>{balance} б.</b>).",
                parse_mode="HTML",
            )
            return
        action_text = f"Списано <b>{amount} б.</b>"

    new_balance = await crud.get_bonus_balance(target_id)
    await record_admin(message.from_user.id, "Бонусы", f"{target_id} · {amount:+}")
    logger.info(
        f"Admin {message.from_user.id} updated bonus for {target_id}: "
        f"delta={amount}, new_balance={new_balance}"
    )
    await message.answer(
        f"✅ {action_text} пользователю <code>{target_id}</code>.\n"
        f"Текущий баланс: <b>{new_balance} б.</b> ({new_balance} ₽)",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
#  USER LIST
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "admin:users")
async def admin_users(callback: CallbackQuery) -> None:
    """Show recent users list."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    total = await crud.count_users()
    recent = await crud.get_all_users(limit=10)

    lines = []
    for u in recent:
        sub = await crud.get_active_subscription(u.telegram_id)
        sub_status = "✅" if sub else "❌"
        name = u.username or u.first_name or str(u.telegram_id)
        lines.append(f"  {sub_status} @{name} (<code>{u.telegram_id}</code>)")

    text = (
        f"👥 <b>Пользователи</b> ({total} всего)\n\n"
        f"Последние 10:\n" + "\n".join(lines)
    )

    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=admin_kb(), parse_mode="HTML"
    )
    await callback.answer()


# ═══════════════════════════════════════════════════════════════
#  PROMO CODE MANAGEMENT
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "admin:promo")
async def admin_promo_menu(callback: CallbackQuery) -> None:
    """Show promo code management menu."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    promos = await crud.list_promo_codes()
    active_count = sum(1 for p in promos if p.is_valid)

    text = (
        f"🎟 <b>Управление промокодами</b>\n\n"
        f"📊 Всего: {len(promos)} | Активных: {active_count}\n\n"
        f"Выбери действие 👇"
    )
    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=admin_promo_kb(), parse_mode="HTML"
    )
    await callback.answer()


# ── Create promo ─────────────────────────────────────────────

@router.callback_query(F.data == "admin:promo_create")
async def admin_promo_create_start(callback: CallbackQuery, state: FSMContext) -> None:
    """Start promo code creation."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    await state.set_state(PromoCreateState.waiting_code)
    await callback.message.edit_text(  # type: ignore[union-attr]
        "🎟 <b>Создание промокода</b>\n\n"
        "Введи код промокода (латиницей, без пробелов):\n"
        "Например: <code>VELTON2026</code>\n\n"
        "Для отмены: /cancel",
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(PromoCreateState.waiting_code)
async def admin_promo_create_code(message: Message, state: FSMContext) -> None:
    """Receive promo code text."""
    if not message.from_user or not is_admin(message.from_user.id):
        return
    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.", reply_markup=admin_kb())
        return

    code = message.text.strip().upper()  # type: ignore[union-attr]

    # Check if already exists
    existing = await crud.get_promo_code(code)
    if existing:
        await message.answer("❌ Промокод с таким кодом уже существует. Введи другой:")
        return

    await state.update_data(code=code)
    await state.set_state(PromoCreateState.waiting_reward_type)

    plans_text = "\n".join(
        f"  <code>{key}</code> — {p['name']} ({p['days']}д)"
        for key, p in PLANS.items()
    )
    await message.answer(
        f"🎟 Код: <code>{code}</code>\n\n"
        f"Что даёт промокод? Напиши:\n\n"
        f"📦 <b>Тариф</b> — напиши код тарифа:\n{plans_text}\n\n"
        f"📅 <b>Дни</b> — напиши число дней, например: <code>7</code> или <code>30</code>\n\n"
        f"Для отмены: /cancel",
        parse_mode="HTML",
    )


@router.message(PromoCreateState.waiting_reward_type)
async def admin_promo_create_reward(message: Message, state: FSMContext) -> None:
    """Receive reward type (plan key or number of days)."""
    if not message.from_user or not is_admin(message.from_user.id):
        return
    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.", reply_markup=admin_kb())
        return

    value = message.text.strip().lower()  # type: ignore[union-attr]

    if value in PLANS:
        await state.update_data(reward_type="plan", reward_plan_key=value, reward_days=PLANS[value]["days"])
    else:
        try:
            days = int(value)
            if days < 1 or days > 3650:
                await message.answer("❌ Введи от 1 до 3650 дней.")
                return
            await state.update_data(reward_type="days", reward_plan_key=None, reward_days=days)
        except ValueError:
            await message.answer("❌ Введи код тарифа или число дней.")
            return

    await state.set_state(PromoCreateState.waiting_max_uses)
    await message.answer(
        "🔢 Сколько раз можно использовать промокод?\n\n"
        "Напиши число (например: <code>1</code>, <code>10</code>, <code>100</code>)\n\n"
        "Для отмены: /cancel",
        parse_mode="HTML",
    )


@router.message(PromoCreateState.waiting_max_uses)
async def admin_promo_create_uses(message: Message, state: FSMContext) -> None:
    """Receive max uses and create the promo code."""
    if not message.from_user or not is_admin(message.from_user.id):
        return
    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.", reply_markup=admin_kb())
        return

    try:
        max_uses = int(message.text.strip())  # type: ignore[arg-type]
        if max_uses < 1:
            await message.answer("❌ Минимум 1 использование.")
            return
    except (ValueError, TypeError):
        await message.answer("❌ Введи число.")
        return

    data = await state.get_data()
    await state.clear()

    try:
        promo = await crud.create_promo_code(
            code=data["code"],
            reward_type=data["reward_type"],
            max_uses=max_uses,
            reward_plan_key=data.get("reward_plan_key"),
            reward_days=data.get("reward_days"),
            reward_traffic_gb=500,
            created_by=message.from_user.id,
        )

        await record_admin(message.from_user.id, "Создан промокод", promo.code)
        reward_text = ""
        if promo.reward_type == "plan" and promo.reward_plan_key:
            plan = PLANS.get(promo.reward_plan_key, {})
            reward_text = f"📦 Тариф: {plan.get('name', promo.reward_plan_key)}"
        elif promo.reward_type == "days":
            reward_text = f"📅 Дней: {promo.reward_days}"

        await message.answer(
            f"✅ <b>Промокод создан!</b>\n\n"
            f"🎟 Код: <code>{promo.code}</code>\n"
            f"{reward_text}\n"
            f"🔢 Использований: 0/{max_uses}\n\n"
            f"Пользователи могут активировать через кнопку «🎟 Промокод» или команду /promo",
            parse_mode="HTML",
            reply_markup=admin_promo_kb(),
        )
    except Exception as e:
        logger.error(f"Promo create error: {e}")
        await message.answer(f"❌ Ошибка создания: {e}", reply_markup=admin_kb())


# ── List promos ──────────────────────────────────────────────

@router.callback_query(F.data == "admin:promo_list")
async def admin_promo_list(callback: CallbackQuery) -> None:
    """Show all promo codes."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    promos = await crud.list_promo_codes()

    if not promos:
        text = "🎟 <b>Промокоды</b>\n\n📭 Промокодов нет."
    else:
        lines = []
        for p in promos:
            status = "✅" if p.is_valid else "❌"
            if p.reward_type == "plan" and p.reward_plan_key:
                plan = PLANS.get(p.reward_plan_key, {})
                reward = f"📦 {plan.get('name', p.reward_plan_key)}"
            else:
                reward = f"📅 {p.reward_days}д"

            lines.append(
                f"{status} <code>{p.code}</code> — {reward} "
                f"({p.used_count}/{p.max_uses})"
            )
        text = f"🎟 <b>Промокоды</b> ({len(promos)}):\n\n" + "\n".join(lines)

    await callback.message.edit_text(  # type: ignore[union-attr]
        text, reply_markup=admin_promo_kb(), parse_mode="HTML"
    )
    await callback.answer()


# ── Delete promo ─────────────────────────────────────────────

@router.callback_query(F.data == "admin:promo_delete")
async def admin_promo_delete_start(callback: CallbackQuery, state: FSMContext) -> None:
    """Start promo deletion."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    await state.set_state(PromoDeleteState.waiting_code)
    await callback.message.edit_text(  # type: ignore[union-attr]
        "🗑 <b>Удаление промокода</b>\n\n"
        "Введи код промокода для удаления:\n\n"
        "Для отмены: /cancel",
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(PromoDeleteState.waiting_code)
async def admin_promo_delete_code(message: Message, state: FSMContext) -> None:
    """Delete promo code."""
    if not message.from_user or not is_admin(message.from_user.id):
        return
    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.", reply_markup=admin_kb())
        return

    code = message.text.strip().upper()  # type: ignore[union-attr]
    await state.clear()

    deleted = await crud.delete_promo_code(code)
    if deleted:
        await record_admin(message.from_user.id, "Удалён промокод", code)
    if deleted:
        await message.answer(
            f"✅ Промокод <code>{code}</code> удалён.",
            parse_mode="HTML",
            reply_markup=admin_promo_kb(),
        )
    else:
        await message.answer(
            f"❌ Промокод <code>{code}</code> не найден.",
            parse_mode="HTML",
            reply_markup=admin_promo_kb(),
        )
