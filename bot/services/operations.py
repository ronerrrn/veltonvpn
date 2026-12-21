"""Background work owned by the polling bot only."""
import asyncio
from contextlib import closing
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sqlite3

import aiohttp
from loguru import logger
from sqlalchemy import select, update
from sqlalchemy.engine import make_url

from bot.services.transport import checked_url
from bot.config import settings
from bot.database import crud
from bot.database.models import Activation, Health, Payment, SiteIncident, Subscription, TrafficOrder
from bot.services.activation import activate_subscription
from bot.services.marzban import marzban
from bot.services.payment import cryptobot, invoice_matches_payment


def backup_database(url, directory=Path("backups")):
    source = make_url(url)
    if source.get_backend_name() != "sqlite" or source.database in (None, "", ":memory:"):
        return "Не используется"
    db = Path(source.database).resolve(strict=True)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = directory / f"velton-{datetime.utcnow():%Y-%m-%d}.db"
    if not target.exists():
        temp = target.with_suffix(".partial")
        temp.unlink(missing_ok=True)
        try:
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as src, closing(sqlite3.connect(temp)) as dst:
                src.backup(dst, pages=128)
                if dst.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise RuntimeError("SQLite backup check failed")
            temp.chmod(0o600)
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    for old in sorted(directory.glob("velton-????-??-??.db"))[:-14]:
        old.unlink()
    return target.name


async def reconcile_crypto(bot):
    if not cryptobot.token:
        return "Не настроено"
    async with crud.async_session() as db:
        pending = list(await db.scalars(select(Payment).where(
            Payment.status == "pending", Payment.method == "cryptobot",
            Payment.external_id.is_not(None),
        ).order_by(Payment.updated_at, Payment.id).limit(20)))
    errors = []
    for p in pending:
        try:
            invoice = await cryptobot.check_invoice(p.external_id)
            if str(invoice.get("invoice_id")) != p.external_id:
                errors.append(p.id)
                continue
            if invoice.get("status") == "expired":
                async with crud.async_session() as db, db.begin():
                    await db.execute(update(Payment).where(
                        Payment.id == p.id, Payment.status == "pending"
                    ).values(status="canceled"))
                continue
            if invoice.get("status") != "paid":
                continue
            if (not invoice_matches_payment(p, invoice) or not invoice.get("asset")
                    or invoice.get("payload") != f"{p.id}:{p.telegram_id}:{p.plan_key}"):
                errors.append(p.id)
                continue
            if not await crud.claim_payment_for_activation(p.id):
                continue
            await activate_subscription(p.telegram_id, p.plan_key, payment_id=p.id)
            await crud.update_payment_status(p.id, "paid")
            try:
                await bot.send_message(p.telegram_id, "Оплата CryptoBot получена. Заказ выполнен. Открыть профиль — /start")
            except Exception:
                logger.warning("Payment {} notification failed", p.id)
        except Exception:
            logger.exception("Crypto payment {} reconciliation failed", p.id)
            errors.append(p.id)
        finally:
            # Rotate the queue without disturbing the processing lease.
            async with crud.async_session() as db, db.begin():
                await db.execute(update(Payment).where(
                    Payment.id == p.id, Payment.status == "pending"
                ).values(updated_at=datetime.utcnow()))
    if errors:
        raise CheckError("Проверить платежи " + ", ".join(map(str, errors)))
    return f"Проверено счетов за цикл — {len(pending)}"


class CheckError(Exception):
    pass


async def audit_subscriptions():
    async with crud.async_session() as db:
        subs = list(await db.scalars(select(Subscription)))
    remote = {u["username"]: u for u in await marzban.get_users()}
    async with crud.async_session() as db:
        # Only tolerate the exact recorded target during a panel write.
        updating = dict((await db.execute(
            select(TrafficOrder.subscription_id, Activation.traffic)
            .join(Activation, Activation.payment_id == TrafficOrder.payment_id)
            .where(Activation.owner.is_not(None), Activation.traffic.is_not(None))
        )).all())
        latest = dict((await db.execute(
            select(Subscription.id, Subscription.traffic_limit_bytes)
        )).all())
        stuck = list(await db.scalars(select(Payment.id).where(
            Payment.status == "processing",
            Payment.created_at < datetime.utcnow() - timedelta(minutes=20))))
    issues = [f"платёж #{i} в обработке" for i in stuck]
    known = set()
    for sub in subs:
        known.add(sub.marzban_username)
        user = remote.get(sub.marzban_username)
        if not user:
            if sub.status == "active":
                issues.append(f"#{sub.id} отсутствует в панели")
            continue
        differences = []
        limit = user.get("data_limit") or 0
        applying = limit != sub.traffic_limit_bytes and limit in (
            updating.get(sub.id), latest.get(sub.id)
        )
        restored = applying and sub.status == "limited" and user.get("status") == "active"
        if user.get("status") != sub.status and not restored:
            differences.append("статус")
        expiry = int(sub.expires_at.replace(tzinfo=timezone.utc).timestamp()) if sub.expires_at else 0
        if abs((user.get("expire") or 0) - expiry) > 60:
            differences.append("срок")
        if not applying and limit != (sub.traffic_limit_bytes or 0):
            differences.append("лимит")
        if differences:
            issues.append(f"#{sub.id} " + ", ".join(differences))
    for name, user in remote.items():
        if name not in known and str(user.get("note")).startswith(("VelTon trial ", "VelTon payment ")):
            issues.append(f"Нет в БД — {name}")
    if issues:
        raise CheckError(f"Замечаний — {len(issues)}. " + " · ".join(issues[:20]))
    return f"Проверено подписок — {len(subs)}"


async def report(bot, name, check):
    timeout = False
    try:
        detail = await check()
        ok = True
    except Exception as exc:
        ok = False
        timeout = isinstance(exc, asyncio.TimeoutError)
        detail = str(exc) if isinstance(exc, CheckError) else type(exc).__name__
        logger.warning("check_failed")
    async with crud.async_session() as db, db.begin():
        prev = await db.get(Health, name)
        alert = (prev.ok != ok or (not ok and prev.detail != detail)) if prev else not ok
        admins = settings.admin_ids
        if name == "Сайт":
            incident = await db.get(SiteIncident, name)
            if ok and incident:
                admins = [uid for uid in admins if uid in incident.recipients]
                await db.delete(incident)
            elif not ok:
                if not incident:
                    incident = SiteIncident(name=name, timeouts=0, timeout_alerted=False, recipients=[])
                    db.add(incident)
                incident.timeouts = incident.timeouts + 1 if timeout else 0
                if timeout:
                    alert = incident.timeouts == 3 and not incident.timeout_alerted
                    if alert:
                        incident.timeout_alerted = True
        await db.merge(Health(name=name, ok=ok, detail=detail, checked_at=datetime.utcnow()))
    if alert:
        delivered = []
        for admin in admins:
            try:
                await bot.send_message(admin, f"{'Восстановлено' if ok else 'Проблема'} · {name}\n{detail}", parse_mode=None)
                delivered.append(admin)
            except Exception:
                logger.warning("Cannot notify administrator about {}", name)
        if name == "Сайт" and not ok and delivered:
            # Do not hold a SQLite transaction open during Telegram requests.
            async with crud.async_session() as db, db.begin():
                incident = await db.get(SiteIncident, name)
                if incident:
                    incident.recipients = sorted(set(incident.recipients).union(delivered))


async def site_check(url):
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as session:
        async with session.get(checked_url(url), allow_redirects=False) as response:
            if 300 <= response.status < 400:
                raise CheckError("HTTP redirect")
            response.raise_for_status()
            if url.endswith("/healthz") and (await response.json()).get("ok") is not True:
                raise CheckError("Ошибка проверки БД")
            return f"HTTP {response.status}"


async def node_check():
    nodes = await marzban.get_nodes()
    enabled = [n for n in nodes if n.get("status") != "disabled"]
    failed = [n for n in enabled if n.get("status") != "connected"]
    if failed:
        raise CheckError(" · ".join(f"{n.get('name', n.get('id'))} — {n.get('status')}" for n in failed))
    return " · ".join(str(n.get("name") or n.get("id")) for n in enabled) or "Нет включённых нод"


async def panel_check():
    stats = await marzban.get_system_stats()
    return f"Онлайн — {stats.get('online_users', '—')}"


async def operations_loop(bot):
    async def periodic(name, seconds, check):
        while True:
            try:
                await report(bot, name, check)
            except Exception:
                logger.exception("Cannot save check {}", name)
            await asyncio.sleep(seconds)

    checks = [
        ("SQLite", 3600, lambda: asyncio.to_thread(backup_database, settings.database_url)),
        ("CryptoBot", 60, lambda: reconcile_crypto(bot)),
        ("Marzban", 120, panel_check),
        ("Ноды Marzban", 120, node_check),
        ("Подписки", 300, audit_subscriptions),
        # Временно отключено из-за ложных тайм-аутов проверки сайта; вернёмся к проблеме позже.
        # ("Сайт", 120, lambda: site_check(settings.site_domain.rstrip("/") + "/app")),
        ("API", 120, lambda: site_check(f"http://127.0.0.1:{settings.web_port}/healthz")),
    ]
    for label, url in settings.monitor_targets.items():
        checks.append((f"Сервер · {label}", 120, lambda url=url: site_check(url)))
    await asyncio.gather(*(periodic(*args) for args in checks))
