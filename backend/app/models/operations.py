"""Operations data kept separately from payment, entitlement and order snapshots."""

from collections import Counter
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, Text, event, inspect
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base
from app.models.models import InventoryItem, new_id, utcnow


class Warehouse(Base):
    """Additional warehouses. All existing stock belongs to the implicit main depot."""

    __tablename__ = "warehouses"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    address: Mapped[str] = mapped_column(String(300))


class StockMovement(Base):
    __tablename__ = "stock_movements"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.id"), index=True)
    warehouse_id: Mapped[str] = mapped_column(String(36))
    to_warehouse_id: Mapped[str | None] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(32))
    quantity: Mapped[int] = mapped_column(Integer)
    delta: Mapped[int] = mapped_column(Integer)
    before_count: Mapped[int | None] = mapped_column(Integer)
    order_id: Mapped[str | None] = mapped_column(String(36))
    reason: Mapped[str | None] = mapped_column(String(300))
    supplier: Mapped[str | None] = mapped_column(String(160))
    receipt: Mapped[str | None] = mapped_column(String(100))
    unit_cost_irr: Mapped[int | None] = mapped_column(BigInteger)
    actor_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class OrderNote(Base):
    __tablename__ = "order_notes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Reconciliation(Base):
    """A staff decision never changes settlement or unlocks goods."""

    __tablename__ = "payment_reconciliations"
    payment_id: Mapped[str] = mapped_column(ForeignKey("payments.id"), primary_key=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    outcome: Mapped[str] = mapped_column(String(32))
    evidence: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


@event.listens_for(Session, "before_flush")
def log_allocations(session, flush_context, instances):
    """Group ORM transitions in the same transaction. Bulk stock commands log separately."""
    changes = Counter()
    for item in session.dirty:
        if not isinstance(item, InventoryItem):
            continue
        attrs = inspect(item).attrs
        history = attrs.status.history
        if not history.has_changes() or not history.deleted:
            continue
        before = history.deleted[0]
        order_id = item.order_id or next(iter(attrs.order_id.history.deleted), None)
        changes[(item.plan_id, item.warehouse_id, order_id, before, item.status)] += 1
    for (plan_id, warehouse, order_id, before, after), count in changes.items():
        session.add(
            StockMovement(
                plan_id=plan_id,
                warehouse_id=warehouse,
                order_id=order_id,
                kind=f"{before}_{after}",
                quantity=count,
                delta=count * (int(after == "available") - int(before == "available")),
            )
        )
    if any(isinstance(row, StockMovement) for row in session.dirty | session.deleted):
        raise ValueError("Inventory history is append-only")
