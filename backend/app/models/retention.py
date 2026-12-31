from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.money import MoneyColumn
from app.models.models import new_id, utcnow


class RetentionSettings(Base):
    __tablename__ = "retention_settings"

    profile: Mapped[str] = mapped_column(String(48), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer)
    settings: Mapped[dict] = mapped_column(JSON)


class RetentionAccount(Base):
    __tablename__ = "retention_accounts"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    referrer_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), index=True)
    debt: Mapped[int] = mapped_column(BigInteger, default=0)
    email_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    sms_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RetentionAward(Base):
    __tablename__ = "retention_awards"
    __table_args__ = (
        UniqueConstraint("order_id", "kind", name="uq_retention_order_award"),
        Index("ix_retention_expiry", "expires_at", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"))
    kind: Mapped[str] = mapped_column(String(20))
    retained_irr: Mapped[int] = mapped_column(MoneyColumn)
    points: Mapped[int] = mapped_column(Integer)
    remaining: Mapped[int] = mapped_column(Integer)
    reversed: Mapped[int] = mapped_column(Integer, default=0)
    expired: Mapped[int] = mapped_column(Integer, default=0)
    spend_step_irr: Mapped[int] = mapped_column(MoneyColumn)
    earn_numerator: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RetentionEntry(Base):
    __tablename__ = "retention_entries"
    __table_args__ = (
        UniqueConstraint("user_id", "kind", "reference", name="uq_retention_entry"),
        Index("ix_retention_activity", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(24))
    reference: Mapped[str] = mapped_column(String(80))
    points: Mapped[int] = mapped_column(Integer)
    amount_irr: Mapped[int] = mapped_column(MoneyColumn, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RetentionVoucher(Base):
    __tablename__ = "retention_vouchers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    digest: Mapped[str] = mapped_column(String(64), unique=True)
    label: Mapped[str] = mapped_column(String(80))
    amount_irr: Mapped[int] = mapped_column(MoneyColumn)
    recipient_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
