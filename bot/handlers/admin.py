"""VelTon VPN Bot — Admin handlers."""

from datetime import datetime, timedelta

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot.config import PLANS, get_total_traffic_bytes, settings
from bot.database import crud
from bot.keyboards.inline import admin_kb, admin_promo_kb, back_kb, main_menu_kb
from bot.services.marzban import marzban
from bot.utils.helpers import format_bytes, generate_vpn_username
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
        "🔧 <b>Админ-панель VelTon VPN</b>\nнюхай быстрее!\n"
        "Выбери действие 👇",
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

        vpn_username = generate_vpn_username(target_id, tg_username)
        total_traffic = get_total_traffic_bytes(plan_key)

        existing = await crud.get_active_subscription(target_id)
        if existing:
            await marzban.extend_user(
                username=existing.marzban_username,
                extra_days=plan["days"],
                extra_traffic_bytes=total_traffic,
            )
            action_text = "продлена"
        else:
            display_name = f"VelTonVPN - @{tg_username}" if tg_username else "VelTonVPN"
            await marzban.create_user(
                username=vpn_username,
                days=plan["days"],
                traffic_bytes=total_traffic,
                note=display_name,
            )
            sub_url = await marzban.get_subscription_url(vpn_username)
            expires_at = datetime.utcnow() + timedelta(days=plan["days"])

            await crud.create_subscription(
                telegram_id=target_id,
                marzban_username=vpn_username,
                plan_key=plan_key,
                subscription_url=sub_url or "",
                traffic_limit_bytes=total_traffic,
                expires_at=expires_at,
            )

            await crud.create_payment(
                telegram_id=target_id,
                plan_key=plan_key,
                method="admin_grant",
                amount=0,
                currency="FREE",
            )
            action_text = "создана"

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
#  USER LIST
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "admin:users")
async def admin_users(callback: CallbackQuery) -> None:
    """Show recent users list."""
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    users = await crud.get_all_users()
    total = len(users)
    recent = users[-10:]

    lines = []
    for u in reversed(recent):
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
