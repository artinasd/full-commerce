"""Cart campaigns and immutable per-order discount allocations."""

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.money import MoneyColumn
from app.models.models import new_id, utcnow


class PromotionCampaign(Base):
    __tablename__ = "promotion_campaigns"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(String(120))
    code: Mapped[str | None] = mapped_column(String(40), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean)
    priority: Mapped[int] = mapped_column(Integer)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rules: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PromotionRedemption(Base):
    __tablename__ = "promotion_redemptions"
    __table_args__ = (Index("ix_promotion_redemptions_order", "order_id"),)

    campaign_id: Mapped[str] = mapped_column(ForeignKey("promotion_campaigns.id"), primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    code: Mapped[str | None] = mapped_column(String(40))
    merchandise_irr: Mapped[int] = mapped_column(MoneyColumn)
    freight_irr: Mapped[int] = mapped_column(MoneyColumn)
    allocations: Mapped[dict] = mapped_column(JSON)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
