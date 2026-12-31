from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.core.money import MoneyColumn


def new_id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(UTC)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str | None] = mapped_column(String(255), unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(20), unique=True, index=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, index=True)
    telegram_username: Mapped[str | None] = mapped_column(String(64))
    first_name: Mapped[str | None] = mapped_column(String(120))
    wallet_balance: Mapped[int] = mapped_column(MoneyColumn, default=0, nullable=False)
    referral_code: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    referred_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Null on historical admins means the original owner. Staff roles use
    # either a built-in key or the ID of an explicitly created StaffRole.
    staff_role: Mapped[str | None] = mapped_column(String(36), index=True)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    phone_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    encrypted_addresses: Mapped[str | None] = mapped_column(Text)
    marketing_email_opt_in: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    marketing_sms_opt_in: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    failed_cod_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True, index=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    orders: Mapped[list[Order]] = relationship(back_populates="user", lazy="raise")


class StaffRole(Base):
    __tablename__ = "staff_roles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    permissions: Mapped[list[str]] = mapped_column(JSON)


class StaffInvitation(Base):
    __tablename__ = "staff_invitations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    role: Mapped[str] = mapped_column(String(36))
    digest: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    emailed: Mapped[bool] = mapped_column(Boolean)


class CustomerNote(Base):
    __tablename__ = "customer_notes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    customer_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    encrypted_note: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuthToken(Base):
    __tablename__ = "auth_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(24), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Product(Base):
    __tablename__ = "products"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    brand_id: Mapped[str | None] = mapped_column(ForeignKey("brands.id"), index=True)
    brand: Mapped[str] = mapped_column(String(60), default="")
    tagline: Mapped[str] = mapped_column(String(200), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    features: Mapped[list] = mapped_column(JSON, default=list)
    accent: Mapped[str] = mapped_column(String(16), default="#7DD3FC")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    seo_title: Mapped[str] = mapped_column(String(160), server_default="", default="")
    seo_description: Mapped[str] = mapped_column(String(320), server_default="", default="")
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    publish_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)

    photo_revision: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    photos: Mapped[list[ProductPhoto]] = relationship(
        lazy="selectin", order_by="ProductPhoto.position", cascade="all, delete-orphan"
    )
    plans: Mapped[list[Plan]] = relationship(
        back_populates="product", lazy="selectin", order_by="Plan.sort_order", cascade="all, delete-orphan"
    )


class ProductPhoto(Base):
    __tablename__ = "product_photos"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    alt: Mapped[str] = mapped_column(String(180))
    image: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    thumbnail: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)


class DigitalAsset(Base):
    __tablename__ = "digital_assets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    filename: Mapped[str] = mapped_column(String(128))
    encrypted_payload: Mapped[str] = mapped_column(Text, deferred=True)


class Plan(Base):
    __tablename__ = "plans"
    low_stock_threshold: Mapped[int | None] = mapped_column(Integer)
    digital_access_days: Mapped[int | None] = mapped_column(Integer)

    barcode: Mapped[str | None] = mapped_column(String(80), unique=True)
    cost_irr: Mapped[int | None] = mapped_column(BigInteger)
    weight_g: Mapped[int | None] = mapped_column(Integer)
    dimensions_mm: Mapped[list | None] = mapped_column(JSON)
    options: Mapped[dict | None] = mapped_column(JSON)
    swatches: Mapped[dict | None] = mapped_column(JSON)
    photo_ids: Mapped[list | None] = mapped_column(JSON)

    # Plans are the existing purchasable variants. Preserve their stable IDs.
    sku: Mapped[str | None] = mapped_column(String(80), unique=True, index=True)
    fulfillment: Mapped[str] = mapped_column(String(16), default="account", server_default="account")
    asset_id: Mapped[str | None] = mapped_column(String(36))

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    product_id: Mapped[str] = mapped_column(String(36), ForeignKey("products.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    duration_days: Mapped[int] = mapped_column(Integer, default=30)
    price_irr: Mapped[int] = mapped_column(MoneyColumn, default=0)
    price_usdt: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    compare_at_price_irr: Mapped[int | None] = mapped_column(MoneyColumn, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    product: Mapped[Product] = relationship(back_populates="plans")


class InventoryItem(Base):
    __tablename__ = "inventory_items"
    warehouse_id: Mapped[str] = mapped_column(String(36), default="main", server_default="main")
    unit_cost_irr: Mapped[int | None] = mapped_column(BigInteger)
    batch_code: Mapped[str | None] = mapped_column(String(100))
    expires_on: Mapped[date | None] = mapped_column(Date)
    serial_number: Mapped[str | None] = mapped_column(String(100))
    __table_args__ = (
        Index("ix_inventory_plan_status_created", "plan_id", "status", "created_at"),
        Index("ix_inventory_plan_status_expiry", "plan_id", "status", "expires_on"),
        Index("ix_inventory_items_reserved_until", "reserved_until"),
        Index("uq_inventory_plan_serial", "plan_id", "serial_number", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    plan_id: Mapped[str] = mapped_column(String(36), ForeignKey("plans.id", ondelete="CASCADE"), index=True)
    encrypted_payload: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="available", index=True)
    reserved_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    order_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    warranty_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    sold_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        Index("ix_orders_status_deadline", "status", "payment_deadline"),
        Index("ix_orders_status_expires", "status", "expires_at"),
        Index("ix_orders_user_paid", "user_id", "paid_at"),
    )

    is_cart: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    shipment: Mapped[Shipment | None] = relationship(lazy="selectin")
    lines: Mapped[list[OrderLine]] = relationship(lazy="selectin", order_by="OrderLine.position")

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index=True)
    plan_id: Mapped[str] = mapped_column(String(36), ForeignKey("plans.id"), index=True)
    inventory_item_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    product_label: Mapped[str | None] = mapped_column(String(120))
    plan_label: Mapped[str | None] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(24), default="pending_payment", index=True)
    payment_method: Mapped[str] = mapped_column(String(20), default="rial")
    currency: Mapped[str] = mapped_column(String(8), default="IRR")
    amount_irr: Mapped[int] = mapped_column(MoneyColumn, default=0)
    amount_usdt: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    discount_irr: Mapped[int] = mapped_column(MoneyColumn, default=0, nullable=False)
    promo_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    encrypted_customer_note: Mapped[str | None] = mapped_column(Text)
    auto_renew: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    renewal_of_order_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    duration_days: Mapped[int | None] = mapped_column(Integer)
    payment_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    renewal_reminder_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True, nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship(back_populates="orders")
    plan: Mapped[Plan] = relationship(lazy="selectin")
    payments: Mapped[list[Payment]] = relationship(back_populates="order", lazy="selectin")


class Shipment(Base):
    __tablename__ = "shipments"

    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    encrypted_details: Mapped[str] = mapped_column(Text)
    guest_digest: Mapped[str | None] = mapped_column(String(64), unique=True)
    zone: Mapped[str] = mapped_column(String(64))
    tax_bps: Mapped[int] = mapped_column(Integer)
    return_days: Mapped[int] = mapped_column(Integer)
    shipping_method_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    shipping_method_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    shipping_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    postal_verification_status: Mapped[str] = mapped_column(
        String(24), default="unverified", server_default="unverified", nullable=False
    )
    cod_fee_irr: Mapped[int] = mapped_column(MoneyColumn, default=0, server_default="0", nullable=False)


class OrderLine(Base):
    """One unit per line so allocations, delivery and refunds have stable independent IDs."""

    __tablename__ = "order_lines"
    cost_irr: Mapped[int | None] = mapped_column(BigInteger)
    industry_snapshot: Mapped[str | None] = mapped_column(Text, deferred=True)
    production_status: Mapped[str | None] = mapped_column(String(20))
    replacement: Mapped[dict | None] = mapped_column(JSON)
    replacement_item_id: Mapped[str | None] = mapped_column(String(36))
    replacement_cost_irr: Mapped[int | None] = mapped_column(BigInteger)
    __table_args__ = (
        UniqueConstraint("order_id", "position", name="uq_order_position"),
        UniqueConstraint("refund_reference", name="uq_line_refund"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"))
    position: Mapped[int] = mapped_column(Integer)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.id"), index=True)
    sku: Mapped[str | None] = mapped_column(String(80))
    barcode: Mapped[str | None] = mapped_column(String(128))
    options: Mapped[dict[str, str] | None] = mapped_column(JSON)
    product_name: Mapped[str | None] = mapped_column(String(120))
    plan_name: Mapped[str | None] = mapped_column(String(160))
    duration_days: Mapped[int | None] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(8))
    amount: Mapped[int] = mapped_column(BigInteger)
    amount_irr: Mapped[int] = mapped_column(MoneyColumn)
    fulfillment: Mapped[str] = mapped_column(String(16))
    inventory_item_id: Mapped[str | None] = mapped_column(String(36))
    asset_id: Mapped[str | None] = mapped_column(ForeignKey("digital_assets.id"))
    course_id: Mapped[str | None] = mapped_column(ForeignKey("courses.id", name="fk_order_lines_course_id"), index=True)
    status: Mapped[str] = mapped_column(String(24))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    refund_reference: Mapped[str | None] = mapped_column(String(160))
    tax: Mapped[int] = mapped_column(MoneyColumn, server_default="0", default=0)
    freight: Mapped[int] = mapped_column(MoneyColumn, server_default="0", default=0)
    shipment_group: Mapped[str] = mapped_column(
        String(48), default="default", server_default="default", nullable=False
    )
    cod_fee: Mapped[int] = mapped_column(MoneyColumn, server_default="0", default=0, nullable=False)
    refunded_amount: Mapped[int] = mapped_column(MoneyColumn, server_default="0", default=0, nullable=False)
    campaign_discount_irr: Mapped[int] = mapped_column(MoneyColumn, server_default="0", default=0, nullable=False)
    carrier: Mapped[str | None] = mapped_column(String(80))
    tracking: Mapped[str | None] = mapped_column(String(100))
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    return_reason: Mapped[str | None] = mapped_column(String(400))
    return_reply: Mapped[str | None] = mapped_column(String(400))
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    restocked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        Index("uq_payment_authority", "gateway", "authority", unique=True),
        Index("uq_payment_settlement", "gateway", "settlement_id", unique=True),
        Index("ix_payments_gateway_status_created", "gateway", "status", "created_at"),
    )
    settlement_id: Mapped[str | None] = mapped_column(String(160))

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    order_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("orders.id"), nullable=True, index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True, index=True)
    gateway: Mapped[str] = mapped_column(String(24))
    kind: Mapped[str] = mapped_column(String(16), default="order")
    amount: Mapped[int] = mapped_column(MoneyColumn, default=0)
    currency: Mapped[str] = mapped_column(String(8), default="IRR")
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    authority: Mapped[str | None] = mapped_column(String(120), nullable=True)
    payment_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True, nullable=True)

    order: Mapped[Order | None] = relationship(back_populates="payments")


class CheckoutRequest(Base):
    __tablename__ = "checkout_requests"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    request: Mapped[dict] = mapped_column(JSON)
    payment_id: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=True, index=True
    )


class WalletTransaction(Base):
    __tablename__ = "wallet_transactions"
    __table_args__ = (Index("uq_wallet_posting", "user_id", "kind", "reference", unique=True),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index=True)
    amount: Mapped[int] = mapped_column(MoneyColumn)
    kind: Mapped[str] = mapped_column(String(24))
    reference: Mapped[str | None] = mapped_column(String(80), nullable=True)
    description: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ReferralReward(Base):
    __tablename__ = "referral_rewards"
    __table_args__ = (Index("uq_referral_rewards_order_id", "order_id", unique=True),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    referrer_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index=True)
    referred_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    order_id: Mapped[str] = mapped_column(String(36), ForeignKey("orders.id"))
    amount_irr: Mapped[int] = mapped_column(MoneyColumn, default=0)
    status: Mapped[str] = mapped_column(String(16), default="credited")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class SupportTicket(Base):
    __tablename__ = "support_tickets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index=True)
    subject: Mapped[str] = mapped_column(String(160), default="گفتگو با پشتیبانی")
    status: Mapped[str] = mapped_column(String(16), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SupportMessage(Base):
    __tablename__ = "support_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    ticket_id: Mapped[str] = mapped_column(String(36), ForeignKey("support_tickets.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ReplacementRequest(Base):
    __tablename__ = "replacement_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    order_id: Mapped[str] = mapped_column(String(36), ForeignKey("orders.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_status_retry_created", "status", "next_retry_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(160), nullable=True, unique=True)
    kind: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(400), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_created_at", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(60), index=True)
    entity: Mapped[str] = mapped_column(String(40), default="")
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PostCategory(Base):
    __tablename__ = "post_categories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(300), default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Post(Base):
    __tablename__ = "posts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(220))
    excerpt: Mapped[str] = mapped_column(String(400), default="")
    content_md: Mapped[str] = mapped_column(Text, default="")
    cover_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    category_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("post_categories.id"), nullable=True, index=True)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    author_name: Mapped[str] = mapped_column(String(120), default="تیم هوش کارت")
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    reading_minutes: Mapped[int] = mapped_column(Integer, default=1)
    seo_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    seo_description: Mapped[str | None] = mapped_column(String(320), nullable=True)
    views: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    category: Mapped[PostCategory | None] = relationship(lazy="selectin")


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (UniqueConstraint("user_id", "product_id", name="uq_review_user_product"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    product_id: Mapped[str] = mapped_column(String(36), ForeignKey("products.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    order_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    rating: Mapped[int] = mapped_column(Integer, default=5)
    title: Mapped[str] = mapped_column(String(120), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="published", index=True)
    merchant_response: Mapped[str | None] = mapped_column(Text)
    merchant_responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    product: Mapped[Product] = relationship(lazy="selectin")
    user: Mapped[User] = relationship(lazy="selectin")


class PromoCode(Base):
    __tablename__ = "promo_codes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    code: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(16), default="percent")  # percent | fixed
    value: Mapped[int] = mapped_column(MoneyColumn, default=10)
    max_uses: Mapped[int | None] = mapped_column(Integer, nullable=True)
    used_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    product_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class StockAlert(Base):
    __tablename__ = "stock_alerts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    product_id: Mapped[str] = mapped_column(String(36), ForeignKey("products.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("plans.id", ondelete="CASCADE"), nullable=True, index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Bundle(Base):
    __tablename__ = "bundles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    plan_ids: Mapped[list] = mapped_column(JSON, default=list)
    discount_percent: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class CatalogEntry:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    description: Mapped[str] = mapped_column(Text, default="")
    image: Mapped[str] = mapped_column(String(512), default="")
    icon: Mapped[str] = mapped_column(String(512), default="")
    seo_title: Mapped[str] = mapped_column(String(160), default="")
    seo_description: Mapped[str] = mapped_column(String(320), default="")


class Category(CatalogEntry, Base):
    __tablename__ = "categories"
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("categories.id"), index=True)


class Brand(CatalogEntry, Base):
    __tablename__ = "brands"


class Collection(CatalogEntry, Base):
    __tablename__ = "collections"
    rules: Mapped[dict] = mapped_column(JSON, default=dict)


class ProductCategory(Base):
    __tablename__ = "product_categories"
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id"), primary_key=True, index=True)


class CollectionProduct(Base):
    __tablename__ = "collection_products"
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    collection_id: Mapped[str] = mapped_column(ForeignKey("collections.id", ondelete="CASCADE"), primary_key=True, index=True)


class Attribute(Base):
    __tablename__ = "attributes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(20))
    group: Mapped[str] = mapped_column(String(80), default="")
    unit: Mapped[str] = mapped_column(String(32), default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    choices: Mapped[list] = mapped_column(JSON, default=list)
    filterable: Mapped[bool] = mapped_column(Boolean, default=True)
    searchable: Mapped[bool] = mapped_column(Boolean, default=True)
    comparable: Mapped[bool] = mapped_column(Boolean, default=True)


class CategoryAttribute(Base):
    __tablename__ = "category_attributes"
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"), primary_key=True)
    attribute_id: Mapped[str] = mapped_column(ForeignKey("attributes.id"), primary_key=True)
    required: Mapped[bool] = mapped_column(Boolean, default=False)


class AttributeValue(Base):
    __tablename__ = "attribute_values"
    __table_args__ = (Index("ix_attr_value_product", "attribute_id", "value", "product_id"),)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    attribute_id: Mapped[str] = mapped_column(ForeignKey("attributes.id"), primary_key=True)
    value: Mapped[str] = mapped_column(String(240), primary_key=True)


class VariantOption(Base):
    __tablename__ = "variant_options"
    __table_args__ = (Index("ix_option_axis_value", "axis", "value", "plan_id"),)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"), primary_key=True)
    axis: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(String(80))
