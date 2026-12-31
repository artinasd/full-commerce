"""Exact-quantity grocery offers, FEFO lots and customer-approved pick requests."""

from datetime import date, datetime

from sqlalchemy import JSON, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.models import new_id, utcnow


class GroceryVariant(Base):
    __tablename__ = "grocery_variants"
    __table_args__ = (
        CheckConstraint("unit IN ('kg','l','each')", name="ck_grocery_variant_unit"),
        CheckConstraint(
            "increment > 0 AND minimum >= increment AND maximum >= minimum",
            name="ck_grocery_variant_quantity",
        ),
    )
    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"), primary_key=True)
    unit: Mapped[str] = mapped_column(String(4))
    minimum: Mapped[int] = mapped_column(Integer)
    maximum: Mapped[int] = mapped_column(Integer)
    increment: Mapped[int] = mapped_column(Integer)


class GroceryBatch(Base):
    __tablename__ = "grocery_batches"
    __table_args__ = (
        CheckConstraint("received > 0 AND remaining >= 0 AND remaining <= received", name="ck_grocery_batch_quantity"),
        Index("ix_grocery_batch_fefo", "plan_id", "expires_on", "id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    plan_id: Mapped[str] = mapped_column(ForeignKey("grocery_variants.plan_id"))
    label: Mapped[str] = mapped_column(String(100))
    expires_on: Mapped[date | None] = mapped_column(Date)
    received: Mapped[int] = mapped_column(Integer)
    remaining: Mapped[int] = mapped_column(Integer)
    quarantined: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GroceryRequest(Base):
    __tablename__ = "grocery_requests"
    __table_args__ = (
        Index("ix_grocery_request_owner", "user_id", "created_at"),
        Index("ix_grocery_request_expiry", "state", "expires_at"),
        CheckConstraint(
            "state IN ('requested','picked','approved','ordered','packed','shipped','delivered','expired','cancelled')",
            name="ck_grocery_request_state",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.id"), unique=True)
    requested: Mapped[list[dict]] = mapped_column(JSON)
    proposal: Mapped[list[dict] | None] = mapped_column(JSON)
    substitutes: Mapped[bool] = mapped_column(Boolean)
    revision: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(16))
    courier: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class GroceryAllocation(Base):
    __tablename__ = "grocery_allocations"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_grocery_allocation_quantity"),
        Index("ix_grocery_allocations_batch_id", "batch_id"),
    )
    request_id: Mapped[str] = mapped_column(
        ForeignKey("grocery_requests.id", ondelete="CASCADE"), primary_key=True,
    )
    batch_id: Mapped[str] = mapped_column(ForeignKey("grocery_batches.id"), primary_key=True)
    quantity: Mapped[int] = mapped_column(Integer)
