"""VelTon VPN Bot — Database Models."""

from datetime import datetime
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class ChannelMembership(Base):
    """Shared by the polling bot and the web process."""

    __tablename__ = "channel_memberships"

    channel = Column(String(32), primary_key=True)
    telegram_id = Column(BigInteger, primary_key=True)
    subscribed = Column(Boolean, nullable=True)
    checked_at = Column(Float, nullable=False, default=0)
    attempted_at = Column(Float, nullable=False, default=0)
    temporary_failure = Column(Boolean, nullable=False, default=False)
    prompt_id = Column(BigInteger, nullable=True)


class User(Base):
    """Telegram user who interacted with the bot."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    telegram_id = Column(BigInteger, unique=True, nullable=False, index=True)
    username = Column(String(255), nullable=True)
    first_name = Column(String(255), nullable=True)
    last_name = Column(String(255), nullable=True)
    language_code = Column(String(10), default="ru")
    is_blocked = Column(Boolean, default=False)
    referral_code = Column(String(32), unique=True, nullable=True)
    referred_by = Column(BigInteger, nullable=True, index=True)
    # Set once the referral bonus has been credited for this user.
    referral_bonus_awarded = Column(Boolean, default=False)
    # Referral days accumulated by this user, applied on the next activation (legacy).
    pending_bonus_days = Column(Integer, default=0)
    # Stable Marzban identity until the first /start grant is committed.
    pending_trial_username = Column(String(64), nullable=True)
    # Bonus currency balance (1 bonus = 1 RUB), earned from referrals.
    bonus_balance = Column(Integer, default=0)
    # Advertisers earn a cash commission instead of referral bonuses.
    is_advertiser = Column(Boolean, default=False)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    def __repr__(self) -> str:
        return f"<User tg_id={self.telegram_id} username={self.username}>"


class Subscription(Base):
    """VPN subscription tied to a Marzban user."""

    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    telegram_id = Column(BigInteger, nullable=False, index=True)
    marzban_username = Column(String(255), unique=True, nullable=False, index=True)
    plan_key = Column(String(50), nullable=False)
    subscription_url = Column(Text, nullable=True)
    traffic_limit_bytes = Column(BigInteger, nullable=True)
    status = Column(String(20), default="active", index=True)
    expires_at = Column(DateTime, nullable=True)
    notified_24h = Column(Boolean, default=False)
    notified_10h = Column(Boolean, default=False)
    notified_1h = Column(Boolean, default=False)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    def __repr__(self) -> str:
        return f"<Sub user={self.marzban_username} plan={self.plan_key} status={self.status}>"


class SubscriptionDevice(Base):
    """Clients seen updating a particular subscription, not live VPN sessions."""

    __tablename__ = "subscription_devices"
    __table_args__ = (
        UniqueConstraint("subscription_id", "device_hash"),
        {"sqlite_autoincrement": True},
    )

    id = Column(Integer, primary_key=True)
    subscription_id = Column(Integer, nullable=False)
    device_hash = Column(String(64), nullable=False)
    platform = Column(String(48), nullable=False)
    model = Column(String(64), nullable=False)
    name = Column(String(40))
    last_seen = Column(DateTime, nullable=False)
    blocked = Column(Boolean, nullable=False, default=False)


class Payment(Base):
    """Payment record."""

    __tablename__ = "payments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    telegram_id = Column(BigInteger, nullable=False, index=True)
    plan_key = Column(String(50), nullable=False)
    method = Column(String(30), nullable=False)
    amount = Column(Float, nullable=False)
    currency = Column(String(10), nullable=False)
    bonus_spent = Column(Integer, default=0)
    status = Column(String(20), default="pending", index=True)
    external_id = Column(String(255), nullable=True)
    telegram_charge_id = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    def __repr__(self) -> str:
        return f"<Payment tg_id={self.telegram_id} {self.amount} {self.currency} {self.status}>"


class PromoCode(Base):
    """Promotional code for free/discounted subscriptions."""

    __tablename__ = "promo_codes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String(50), unique=True, nullable=False, index=True)
    description = Column(String(255), nullable=True)
    # Reward: what the promo gives
    reward_type = Column(String(20), nullable=False)  # "plan" or "days"
    reward_plan_key = Column(String(50), nullable=True)  # if reward_type == "plan"
    reward_days = Column(Integer, nullable=True)  # if reward_type == "days"
    reward_traffic_gb = Column(Integer, default=500)  # traffic per month
    # Usage limits
    max_uses = Column(Integer, default=1)
    used_count = Column(Integer, default=0)
    # State
    is_active = Column(Boolean, default=True)
    expires_at = Column(DateTime, nullable=True)
    # Personal promo: when set, only this Telegram user can redeem the code.
    bound_telegram_id = Column(BigInteger, nullable=True, index=True)
    created_by = Column(BigInteger, nullable=True)  # admin telegram_id
    created_at = Column(DateTime, default=func.now())

    def __repr__(self) -> str:
        return f"<Promo code={self.code} uses={self.used_count}/{self.max_uses}>"

    @property
    def is_valid(self) -> bool:
        if not self.is_active:
            return False
        if self.used_count >= self.max_uses:
            return False
        if self.expires_at and datetime.utcnow() > self.expires_at:
            return False
        return True


class PromoUsage(Base):
    """Tracks which users used which promo codes."""

    __tablename__ = "promo_usages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    promo_code_id = Column(Integer, nullable=False, index=True)
    telegram_id = Column(BigInteger, nullable=False, index=True)
    used_at = Column(DateTime, default=func.now())


class ReferralBonus(Base):
    """Referral bonus credited for a specific payment (idempotency guard)."""

    __tablename__ = "referral_bonuses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    payment_id = Column(Integer, nullable=False, unique=True, index=True)
    invited_telegram_id = Column(BigInteger, nullable=False, index=True)
    referrer_telegram_id = Column(BigInteger, nullable=False, index=True)
    days = Column(Integer, nullable=False, default=0)
    bonus_amount = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=func.now())

    def __repr__(self) -> str:
        return (
            f"<ReferralBonus payment={self.payment_id} "
            f"bonus={self.bonus_amount} referrer={self.referrer_telegram_id}>"
        )


class BonusWithdrawal(Base):
    """Withdrawal request for regular user bonus balance (1 bonus = 1 RUB)."""

    __tablename__ = "bonus_withdrawals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    telegram_id = Column(BigInteger, nullable=False, index=True)
    amount = Column(Integer, nullable=False)
    status = Column(String(20), default="pending", index=True)
    requisites = Column(Text, nullable=True)
    created_by = Column(BigInteger, nullable=True)  # admin telegram_id
    created_at = Column(DateTime, default=func.now())
    paid_at = Column(DateTime, nullable=True)

    def __repr__(self) -> str:
        return (
            f"<BonusWithdrawal id={self.id} user={self.telegram_id} "
            f"amount={self.amount} status={self.status}>"
        )


class AdvertiserEarning(Base):
    """50% commission credited to an advertiser for an invited payment."""

    __tablename__ = "advertiser_earnings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    payment_id = Column(Integer, nullable=False, unique=True, index=True)
    advertiser_telegram_id = Column(BigInteger, nullable=False, index=True)
    invited_telegram_id = Column(BigInteger, nullable=False, index=True)
    amount = Column(Float, nullable=False)
    currency = Column(String(10), nullable=False)
    percent = Column(Integer, nullable=False, default=50)
    created_at = Column(DateTime, default=func.now())

    def __repr__(self) -> str:
        return (
            f"<AdvertiserEarning payment={self.payment_id} "
            f"amount={self.amount} {self.currency} advertiser={self.advertiser_telegram_id}>"
        )


class AdvertiserPayout(Base):
    """Withdrawal request / payout record for advertisers."""

    __tablename__ = "advertiser_payouts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    advertiser_telegram_id = Column(BigInteger, nullable=False, index=True)
    amount = Column(Float, nullable=False)
    currency = Column(String(10), nullable=False)
    status = Column(String(20), default="pending", index=True)
    requisites = Column(Text, nullable=True)
    comment = Column(Text, nullable=True)
    created_by = Column(BigInteger, nullable=True)  # admin telegram_id
    created_at = Column(DateTime, default=func.now())
    paid_at = Column(DateTime, nullable=True)

    def __repr__(self) -> str:
        return (
            f"<AdvertiserPayout id={self.id} advertiser={self.advertiser_telegram_id} "
            f"amount={self.amount} {self.currency} status={self.status}>"
        )


class ServerRequest(Base):
    """Customer request for renting a personal dedicated VPN server."""

    __tablename__ = "server_requests"

    id = Column(Integer, primary_key=True, autoincrement=True)
    contact = Column(String(255), nullable=False)
    country = Column(String(100), nullable=True)
    purpose = Column(String(255), nullable=True)
    comment = Column(Text, nullable=True)
    status = Column(String(50), default="new")
    created_at = Column(DateTime, default=func.now())

    def __repr__(self) -> str:
        return f"<ServerRequest id={self.id} contact={self.contact} country={self.country}>"



class TrafficOrder(Base):
    """Immutable purchase terms, bound to the subscription at checkout."""

    __tablename__ = "traffic_orders"

    payment_id = Column(Integer, primary_key=True, autoincrement=False)
    subscription_id = Column(Integer, nullable=False)
    traffic_bytes = Column(BigInteger, nullable=False)
    referral_bonus = Column(Integer, nullable=False)


class Activation(Base):
    """Durable Marzban target. A nullable unique owner serializes open purchases."""

    __tablename__ = "activations"

    payment_id = Column(Integer, primary_key=True, autoincrement=False)
    owner = Column(BigInteger, unique=True, nullable=True)
    username = Column(String(255))
    created = Column(Boolean)
    expiry = Column(BigInteger)
    traffic = Column(BigInteger)
    url = Column(Text)


class TrafficSnapshot(Base):
    """Last observed cumulative Marzban counter per UTC day."""

    __tablename__ = "traffic_snapshots"

    subscription_id = Column(Integer, primary_key=True)
    day = Column(String(10), primary_key=True)
    used = Column(BigInteger, nullable=False)


class TrialGrant(Base):
    """Keep the original start even when a purchase changes the plan."""
    __tablename__ = "trial_grants"
    telegram_id = Column(BigInteger, primary_key=True, autoincrement=False)
    started_at = Column(DateTime, nullable=False, default=func.now())


class Feedback(Base):
    __tablename__ = "feedback"
    id = Column(Integer, primary_key=True)
    telegram_id = Column(BigInteger, nullable=False, index=True)
    category = Column(String(16), nullable=False)
    message = Column(Text, nullable=False)
    created_at = Column(DateTime, default=func.now())


class AdminEvent(Base):
    __tablename__ = "admin_events"
    id = Column(Integer, primary_key=True)
    request_id = Column(String(36), unique=True, nullable=False)
    admin_id = Column(BigInteger, nullable=False)
    action = Column(String(40), nullable=False)
    details = Column(Text, nullable=False)
    result = Column(String(120), default="Начато")
    created_at = Column(DateTime, default=func.now())


class Health(Base):
    __tablename__ = "service_health"
    name = Column(String(128), primary_key=True)
    ok = Column(Boolean, nullable=False)
    detail = Column(Text, nullable=False)
    checked_at = Column(DateTime, nullable=False)


class SiteIncident(Base):
    """Keep notification state separate from the latest raw health check."""
    __tablename__ = "site_incidents"
    name = Column(String(128), primary_key=True)
    timeouts = Column(Integer, nullable=False)
    timeout_alerted = Column(Boolean, nullable=False)
    recipients = Column(JSON, nullable=False)
