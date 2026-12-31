"""Phase 3 Iranian ecommerce infrastructure models."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.money import MoneyColumn
from app.models.models import new_id, utcnow


class CarrierShipment(Base):
    """Outbound or return parcel submitted to a manual or external carrier adapter."""

    __tablename__ = "carrier_shipments"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_carrier_shipment_idem"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    order_id: Mapped[str] = mapped_column(String(36), ForeignKey("orders.id"), index=True, nullable=False)
    carrier_code: Mapped[str] = mapped_column(String(32), nullable=False)
    direction: Mapped[str] = mapped_column(String(16), default="outbound", server_default="outbound", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    external_shipment_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    tracking_number: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", server_default="pending", index=True)
    line_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    origin_snapshot: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    destination_encrypted: Mapped[str] = mapped_column(Text, default="", nullable=False)
    weight_g: Mapped[int] = mapped_column(Integer, default=500, server_default="500", nullable=False)
    volumetric_weight_g: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    dimensions_mm: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)
    quoted_fee_irr: Mapped[int] = mapped_column(MoneyColumn, default=0, server_default="0", nullable=False)
    billed_fee_irr: Mapped[int | None] = mapped_column(MoneyColumn, nullable=True)
    cod_amount_irr: Mapped[int] = mapped_column(MoneyColumn, default=0, server_default="0", nullable=False)
    cod_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cod_collection_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    service_type: Mapped[str | None] = mapped_column(String(48), nullable=True)
    tracking_events: Mapped[list[dict]] = mapped_column(JSON, default=list, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(400), nullable=True)
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reconciled_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reconciliation_note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProviderCredential(Base):
    """Encrypted write-only provider secrets stored per isolated merchant deployment."""

    __tablename__ = "provider_credentials"

    provider: Mapped[str] = mapped_column(String(40), primary_key=True)
    encrypted_secrets: Mapped[str] = mapped_column(Text, nullable=False)
    updated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class PaymentRefund(Base):
    """Audited full and partial refund ledger across wallet, Zarinpal reverse, and manual bank transfers."""

    __tablename__ = "payment_refunds"
    __table_args__ = (UniqueConstraint("reference", name="uq_payment_refund_ref"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    order_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("orders.id"), index=True, nullable=True)
    order_line_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("order_lines.id"), index=True, nullable=True
    )
    payment_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("payments.id"), index=True, nullable=True
    )
    actor_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    method: Mapped[str] = mapped_column(String(32), nullable=False)
    amount_irr: Mapped[int] = mapped_column(MoneyColumn, nullable=False)
    merchandise_irr: Mapped[int] = mapped_column(MoneyColumn, default=0, server_default="0", nullable=False)
    freight_irr: Mapped[int] = mapped_column(MoneyColumn, default=0, server_default="0", nullable=False)
    tax_irr: Mapped[int] = mapped_column(MoneyColumn, default=0, server_default="0", nullable=False)
    cod_fee_irr: Mapped[int] = mapped_column(MoneyColumn, default=0, server_default="0", nullable=False)
    reference: Mapped[str] = mapped_column(String(160), nullable=False)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    evidence: Mapped[str] = mapped_column(String(300), default="", server_default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True, nullable=False
    )


class NotificationTemplate(Base):
    """Merchant-editable Persian templates and channel switches per notification event."""

    __tablename__ = "notification_templates"

    event_kind: Mapped[str] = mapped_column(String(48), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    channels: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    sms_template: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    email_subject: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    email_body: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    updated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
