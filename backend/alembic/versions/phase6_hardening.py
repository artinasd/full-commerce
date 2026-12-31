"""Hardening indexes, payment status width, referral uniqueness, and checkout retention timestamp.

Revision ID: phase6_hardening
Revises: phase5_industry
Create Date: 2026-12-31
"""

import sqlalchemy as sa

from alembic import context, op

revision = "phase6_hardening"
down_revision = "phase5_industry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not context.is_offline_mode():
        bind = op.get_bind()
        dupes = bind.execute(
            sa.text(
                "SELECT order_id FROM referral_rewards GROUP BY order_id HAVING COUNT(*) > 1 LIMIT 1"
            )
        ).first()
        if dupes is not None:
            raise RuntimeError(
                "Duplicate referral_rewards rows exist for the same order_id; reconcile before upgrading"
            )

    with op.batch_alter_table("payments") as batch:
        batch.alter_column(
            "status",
            existing_type=sa.String(length=16),
            type_=sa.String(length=24),
            existing_nullable=False,
        )

    with op.batch_alter_table("checkout_requests") as batch:
        batch.add_column(sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_checkout_requests_created_at", "checkout_requests", ["created_at"])

    op.create_index(
        "ix_inventory_items_reserved_until", "inventory_items", ["reserved_until"]
    )
    op.create_index(
        "ix_orders_status_deadline", "orders", ["status", "payment_deadline"]
    )
    op.create_index(
        "ix_orders_status_expires", "orders", ["status", "expires_at"]
    )
    op.create_index("ix_orders_user_paid", "orders", ["user_id", "paid_at"])
    op.create_index(
        "ix_payments_gateway_status_created",
        "payments",
        ["gateway", "status", "created_at"],
    )
    op.create_index(
        "uq_referral_rewards_order_id", "referral_rewards", ["order_id"], unique=True
    )
    op.create_index(
        "ix_notifications_status_retry_created",
        "notifications",
        ["status", "next_retry_at", "created_at"],
    )
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])


def downgrade() -> None:
    if not context.is_offline_mode():
        bind = op.get_bind()
        too_long = bind.execute(
            sa.text("SELECT id FROM payments WHERE LENGTH(status) > 16 LIMIT 1")
        ).first()
        if too_long is not None:
            raise RuntimeError(
                "Cannot narrow payments.status while values longer than 16 characters exist"
            )

    op.drop_index("ix_audit_logs_created_at", table_name="audit_logs")
    op.drop_index("ix_notifications_status_retry_created", table_name="notifications")
    op.drop_index("uq_referral_rewards_order_id", table_name="referral_rewards")
    op.drop_index("ix_payments_gateway_status_created", table_name="payments")
    op.drop_index("ix_orders_user_paid", table_name="orders")
    op.drop_index("ix_orders_status_expires", table_name="orders")
    op.drop_index("ix_orders_status_deadline", table_name="orders")
    op.drop_index("ix_inventory_items_reserved_until", table_name="inventory_items")
    op.drop_index("ix_checkout_requests_created_at", table_name="checkout_requests")

    with op.batch_alter_table("checkout_requests") as batch:
        batch.drop_column("created_at")

    with op.batch_alter_table("payments") as batch:
        batch.alter_column(
            "status",
            existing_type=sa.String(length=24),
            type_=sa.String(length=16),
            existing_nullable=False,
        )
