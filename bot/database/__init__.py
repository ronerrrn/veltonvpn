"""VelTon VPN Bot — Database Engine & Session."""

from sqlalchemy import event, inspect
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from bot.config import settings
from bot.database.models import Base

engine = create_async_engine(settings.database_url, echo=False)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

if settings.database_url.startswith("sqlite"):
    @event.listens_for(engine.sync_engine, "connect")
    def _configure_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA temp_store=MEMORY")
            cursor.execute("PRAGMA cache_size=-16000")
        finally:
            cursor.close()


def _apply_light_migrations(sync_conn) -> None:
    """Add columns that were introduced after the initial schema.

    ``create_all`` only creates missing tables; it never alters existing ones.
    The project uses SQLite by default, so a couple of idempotent ALTERs are
    enough to keep already deployed databases in sync.
    """
    inspector = inspect(sync_conn)
    tables = inspector.get_table_names()

    if "promo_codes" in tables:
        columns = {col["name"] for col in inspector.get_columns("promo_codes")}
        if "bound_telegram_id" not in columns:
            sync_conn.exec_driver_sql(
                "ALTER TABLE promo_codes ADD COLUMN bound_telegram_id BIGINT"
            )

    if "users" in tables:
        columns = {col["name"] for col in inspector.get_columns("users")}
        if "pending_trial_username" not in columns:
            sync_conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN pending_trial_username VARCHAR(64)"
            )
        if "referral_bonus_awarded" not in columns:
            sync_conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN referral_bonus_awarded BOOLEAN DEFAULT 0"
            )
        if "pending_bonus_days" not in columns:
            sync_conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN pending_bonus_days INTEGER DEFAULT 0"
            )
        if "is_advertiser" not in columns:
            sync_conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN is_advertiser BOOLEAN DEFAULT 0"
            )
        if "bonus_balance" not in columns:
            sync_conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN bonus_balance INTEGER DEFAULT 0"
            )

    if "payments" in tables:
        columns = {col["name"] for col in inspector.get_columns("payments")}
        if "bonus_spent" not in columns:
            sync_conn.exec_driver_sql(
                "ALTER TABLE payments ADD COLUMN bonus_spent INTEGER DEFAULT 0"
            )

    if "referral_bonuses" in tables:
        columns = {col["name"] for col in inspector.get_columns("referral_bonuses")}
        if "bonus_amount" not in columns:
            sync_conn.exec_driver_sql(
                "ALTER TABLE referral_bonuses ADD COLUMN bonus_amount INTEGER DEFAULT 0"
            )

    if "users" in tables:
        sync_conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_users_referred_by ON users (referred_by)"
        )
    if "subscriptions" in tables and "trial_grants" in tables and sync_conn.dialect.name == "sqlite":
        sync_conn.exec_driver_sql(
            "INSERT OR IGNORE INTO trial_grants (telegram_id, started_at) "
            "SELECT telegram_id, MIN(created_at) FROM subscriptions "
            "WHERE plan_key='trial' AND created_at IS NOT NULL GROUP BY telegram_id"
        )
    if "subscriptions" in tables:
        columns = {col["name"] for col in inspector.get_columns("subscriptions")}
        for col_name in ("notified_24h", "notified_10h", "notified_1h"):
            if col_name not in columns:
                sync_conn.exec_driver_sql(
                    f"ALTER TABLE subscriptions ADD COLUMN {col_name} BOOLEAN DEFAULT 0"
                )
        sync_conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_subscriptions_status ON subscriptions (status)"
        )
    if "payments" in tables:
        sync_conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_payments_status ON payments (status)"
        )


async def init_db() -> None:
    """Create all tables if they don't exist and apply light migrations."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_apply_light_migrations)


async def get_session() -> AsyncSession:
    async with async_session() as session:
        return session
