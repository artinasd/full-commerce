"""One server-persisted active cart and saved list per registered buyer."""

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.models import utcnow


class CustomerCart(Base):
    __tablename__ = "customer_carts"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    items: Mapped[list[dict]] = mapped_column(JSON, default=list)
    saved: Mapped[list[dict]] = mapped_column(JSON, default=list)
    merged_tokens: Mapped[list[str]] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
