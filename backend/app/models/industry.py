from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.money import MoneyColumn
from app.models.models import new_id, utcnow


class IndustryProduct(Base):
    __tablename__ = "industry_products"

    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    industry: Mapped[str] = mapped_column(String(16))
    settings: Mapped[dict] = mapped_column(JSON)
    revised_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DeliveryQuote(Base):
    __tablename__ = "industry_delivery_quotes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.id"))
    quantity: Mapped[int] = mapped_column(Integer)
    zone: Mapped[str] = mapped_column(String(10))
    encrypted_location: Mapped[str] = mapped_column(Text)
    fee_irr: Mapped[int | None] = mapped_column(MoneyColumn)
    method_id: Mapped[str | None] = mapped_column(String(48))
    order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.id"), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
