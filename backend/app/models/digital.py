from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.models import new_id, utcnow


class StoredFile(Base):
    """Immutable metadata for a private object. Order and lesson references use its ID."""

    __tablename__ = "stored_files"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    filename: Mapped[str] = mapped_column(String(128))
    content_type: Mapped[str] = mapped_column(String(80))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    backend: Mapped[str] = mapped_column(String(8))
    object_key: Mapped[str] = mapped_column(String(36), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DigitalUpload(Base):
    __tablename__ = "digital_uploads"
    __table_args__ = (
        CheckConstraint("offset_bytes >= 0 AND offset_bytes <= size_bytes", name="ck_digital_upload_offset"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    plan_id: Mapped[str | None] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"))
    filename: Mapped[str] = mapped_column(String(128))
    content_type: Mapped[str] = mapped_column(String(80))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    offset_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    backend: Mapped[str] = mapped_column(String(8))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class DownloadSet(Base):
    """A complete immutable version of a variant's file bundle."""

    __tablename__ = "download_sets"
    __table_args__ = (
        CheckConstraint("download_limit IS NULL OR download_limit > 0", name="ck_download_set_limit"),
    )

    asset_id: Mapped[str] = mapped_column(ForeignKey("digital_assets.id"), primary_key=True)
    plan_id: Mapped[str | None] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"), index=True)
    label: Mapped[str] = mapped_column(String(80))
    download_limit: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DownloadSetFile(Base):
    __tablename__ = "download_set_files"

    asset_id: Mapped[str] = mapped_column(ForeignKey("download_sets.asset_id"), primary_key=True)
    file_id: Mapped[str] = mapped_column(ForeignKey("stored_files.id"), primary_key=True)
    position: Mapped[int] = mapped_column(Integer)


class DownloadTicket(Base):
    __tablename__ = "download_tickets"
    __table_args__ = (
        Index("ix_download_tickets_entitlement", "line_id", "file_id", "started_at"),
    )

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    line_id: Mapped[str] = mapped_column(ForeignKey("order_lines.id"))
    file_id: Mapped[str] = mapped_column(ForeignKey("stored_files.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class LicenseFingerprint(Base):
    __tablename__ = "license_fingerprints"

    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"), primary_key=True)
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
