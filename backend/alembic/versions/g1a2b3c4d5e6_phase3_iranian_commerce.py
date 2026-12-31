"""Phase 3: Iranian auth, locations, shipping, carriers, Zarinpal refunds, COD & notifications.

Revision ID: g1a2b3c4d5e6
Revises: f4a5b6c7d8e9
Create Date: 2026-12-30 16:55:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.money import MoneyColumn

revision: str = "g1a2b3c4d5e6"
down_revision: str | None = "f4a5b6c7d8e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("marketing_email_opt_in", sa.Boolean(), server_default=sa.true(), nullable=False)
        )
        batch.add_column(
            sa.Column("marketing_sms_opt_in", sa.Boolean(), server_default=sa.false(), nullable=False)
        )
        batch.add_column(
            sa.Column("failed_cod_count", sa.Integer(), server_default="0", nullable=False)
        )

    with op.batch_alter_table("shipments") as batch:
        batch.add_column(sa.Column("shipping_method_id", sa.String(length=48), nullable=True))
        batch.add_column(sa.Column("shipping_method_name", sa.String(length=120), nullable=True))
        batch.add_column(sa.Column("shipping_snapshot", sa.JSON(), nullable=True))
        batch.add_column(
            sa.Column(
                "postal_verification_status",
                sa.String(length=24),
                server_default="unverified",
                nullable=False,
            )
        )
        batch.add_column(sa.Column("cod_fee_irr", MoneyColumn, server_default="0", nullable=False))

    with op.batch_alter_table("order_lines") as batch:
        batch.add_column(
            sa.Column("shipment_group", sa.String(length=48), server_default="default", nullable=False)
        )
        batch.add_column(sa.Column("cod_fee", MoneyColumn, server_default="0", nullable=False))
        batch.add_column(sa.Column("refunded_amount", MoneyColumn, server_default="0", nullable=False))

    with op.batch_alter_table("stock_alerts") as batch:
        batch.add_column(sa.Column("phone", sa.String(length=20), nullable=True))
        batch.create_index("ix_stock_alerts_phone", ["phone"])

    with op.batch_alter_table("notifications") as batch:
        batch.add_column(sa.Column("phone", sa.String(length=20), nullable=True))
        batch.add_column(sa.Column("dedupe_key", sa.String(length=160), nullable=True))
        batch.create_index("ix_notifications_phone", ["phone"])
        batch.create_unique_constraint("uq_notifications_dedupe_key", ["dedupe_key"])

    op.create_table(
        "carrier_shipments",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("order_id", sa.String(length=36), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("carrier_code", sa.String(length=32), nullable=False),
        sa.Column("direction", sa.String(length=16), server_default="outbound", nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("external_shipment_id", sa.String(length=120), nullable=True),
        sa.Column("tracking_number", sa.String(length=100), nullable=True),
        sa.Column("status", sa.String(length=32), server_default="pending", nullable=False),
        sa.Column("line_ids", sa.JSON(), nullable=False),
        sa.Column("origin_snapshot", sa.JSON(), nullable=False),
        sa.Column("destination_encrypted", sa.Text(), nullable=False),
        sa.Column("weight_g", sa.Integer(), server_default="500", nullable=False),
        sa.Column("volumetric_weight_g", sa.Integer(), server_default="0", nullable=False),
        sa.Column("dimensions_mm", sa.JSON(), nullable=True),
        sa.Column("quoted_fee_irr", MoneyColumn, server_default="0", nullable=False),
        sa.Column("billed_fee_irr", MoneyColumn, nullable=True),
        sa.Column("cod_amount_irr", MoneyColumn, server_default="0", nullable=False),
        sa.Column("cod_collected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cod_collection_ref", sa.String(length=120), nullable=True),
        sa.Column("service_type", sa.String(length=48), nullable=True),
        sa.Column("tracking_events", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=400), nullable=True),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reconciled_by", sa.String(length=36), nullable=True),
        sa.Column("reconciliation_note", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("shipped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("idempotency_key", name="uq_carrier_shipment_idem"),
    )
    op.create_index("ix_carrier_shipments_order_id", "carrier_shipments", ["order_id"])
    op.create_index("ix_carrier_shipments_tracking_number", "carrier_shipments", ["tracking_number"])
    op.create_index("ix_carrier_shipments_status", "carrier_shipments", ["status"])

    op.create_table(
        "provider_credentials",
        sa.Column("provider", sa.String(length=40), primary_key=True),
        sa.Column("encrypted_secrets", sa.Text(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "payment_refunds",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("order_id", sa.String(length=36), sa.ForeignKey("orders.id"), nullable=True),
        sa.Column("order_line_id", sa.String(length=36), sa.ForeignKey("order_lines.id"), nullable=True),
        sa.Column("payment_id", sa.String(length=36), sa.ForeignKey("payments.id"), nullable=True),
        sa.Column("actor_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("method", sa.String(length=32), nullable=False),
        sa.Column("amount_irr", MoneyColumn, nullable=False),
        sa.Column("merchandise_irr", MoneyColumn, server_default="0", nullable=False),
        sa.Column("freight_irr", MoneyColumn, server_default="0", nullable=False),
        sa.Column("tax_irr", MoneyColumn, server_default="0", nullable=False),
        sa.Column("cod_fee_irr", MoneyColumn, server_default="0", nullable=False),
        sa.Column("reference", sa.String(length=160), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=False),
        sa.Column("evidence", sa.String(length=300), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("reference", name="uq_payment_refund_ref"),
    )
    op.create_index("ix_payment_refunds_order_id", "payment_refunds", ["order_id"])
    op.create_index("ix_payment_refunds_order_line_id", "payment_refunds", ["order_line_id"])
    op.create_index("ix_payment_refunds_payment_id", "payment_refunds", ["payment_id"])
    op.create_index("ix_payment_refunds_created_at", "payment_refunds", ["created_at"])

    op.create_table(
        "notification_templates",
        sa.Column("event_kind", sa.String(length=48), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("channels", sa.JSON(), nullable=False),
        sa.Column("sms_template", sa.Text(), server_default="", nullable=False),
        sa.Column("email_subject", sa.String(length=200), server_default="", nullable=False),
        sa.Column("email_body", sa.Text(), server_default="", nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    conn = op.get_bind()
    for table in ("carrier_shipments", "payment_refunds"):
        if conn.execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first():
            raise RuntimeError(f"Refusing downgrade while {table} has rows")
    if conn.execute(sa.text("SELECT 1 FROM orders WHERE payment_method = 'cod' LIMIT 1")).first():
        raise RuntimeError("Refusing downgrade while COD orders exist")

    op.drop_table("notification_templates")
    op.drop_table("payment_refunds")
    op.drop_table("provider_credentials")
    op.drop_table("carrier_shipments")

    with op.batch_alter_table("notifications") as batch:
        batch.drop_constraint("uq_notifications_dedupe_key", type_="unique")
        batch.drop_index("ix_notifications_phone")
        batch.drop_column("dedupe_key")
        batch.drop_column("phone")

    with op.batch_alter_table("stock_alerts") as batch:
        batch.drop_index("ix_stock_alerts_phone")
        batch.drop_column("phone")

    with op.batch_alter_table("order_lines") as batch:
        batch.drop_column("refunded_amount")
        batch.drop_column("cod_fee")
        batch.drop_column("shipment_group")

    with op.batch_alter_table("shipments") as batch:
        batch.drop_column("cod_fee_irr")
        batch.drop_column("postal_verification_status")
        batch.drop_column("shipping_snapshot")
        batch.drop_column("shipping_method_name")
        batch.drop_column("shipping_method_id")

    with op.batch_alter_table("users") as batch:
        batch.drop_column("failed_cod_count")
        batch.drop_column("marketing_sms_opt_in")
        batch.drop_column("marketing_email_opt_in")
