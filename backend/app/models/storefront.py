from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, LargeBinary, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.core.db import Base
from app.models.models import utcnow


class StorefrontDocument(Base):
    __tablename__ = "storefront_documents"

    key: Mapped[str] = mapped_column(String(24), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, default=0)
    published: Mapped[int | None] = mapped_column(Integer)
    scheduled: Mapped[int | None] = mapped_column(Integer)
    publish_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StorefrontRevision(Base):
    __tablename__ = "storefront_revisions"

    key: Mapped[str] = mapped_column(ForeignKey("storefront_documents.key", ondelete="CASCADE"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    content: Mapped[dict] = mapped_column(JSON)
    action: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class StorefrontMedia(Base):
    __tablename__ = "storefront_media"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    alt: Mapped[str] = mapped_column(String(200))
    image: Mapped[bytes] = mapped_column(LargeBinary)
    thumbnail: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class StorefrontAlias(Base):
    __tablename__ = "storefront_aliases"
    __table_args__ = (UniqueConstraint("kind", "slug", name="uq_storefront_alias_kind_slug"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    slug: Mapped[str] = mapped_column(String(80))
    target_id: Mapped[str] = mapped_column(String(36))


class StorefrontMetric(Base):
    __tablename__ = "storefront_metrics"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    area: Mapped[str] = mapped_column(String(12), primary_key=True)
    views: Mapped[int] = mapped_column(Integer)
