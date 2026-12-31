"""Persist checkout requests, settlement identities and purchased terms."""

import sqlalchemy as sa

from alembic import op

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("duration_days", sa.Integer()))
    op.add_column("orders", sa.Column("payment_deadline", sa.DateTime(timezone=True)))
    op.create_index("ix_orders_payment_deadline", "orders", ["payment_deadline"])
    op.add_column("payments", sa.Column("settlement_id", sa.String(160)))
    op.create_table(
        "checkout_requests",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("key", sa.String(128), primary_key=True),
        sa.Column("request", sa.JSON(), nullable=False),
        sa.Column("payment_id", sa.String(36), nullable=False),
    )
    # Preserve replay protection for transactions settled before this migration.
    payment = sa.table(
        "payments",
        sa.column("id"),
        sa.column("gateway"),
        sa.column("payload", sa.JSON),
        sa.column("settlement_id"),
    )
    bind = op.get_bind()
    for row in bind.execute(sa.select(payment.c.id, payment.c.gateway, payment.c.payload)):
        data = row.payload or {}
        ref = data.get("tx_hash") if row.gateway == "crypto" else data.get("ref_id")
        if ref:
            bind.execute(
                payment.update().where(payment.c.id == row.id).values(settlement_id=str(ref).strip().lower())
            )
    # Fail on conflicting history so operators can reconcile it without losing postings.
    op.create_index("uq_payment_authority", "payments", ["gateway", "authority"], unique=True)
    op.create_index("uq_payment_settlement", "payments", ["gateway", "settlement_id"], unique=True)
    op.create_index("uq_wallet_posting", "wallet_transactions", ["user_id", "kind", "reference"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_wallet_posting", table_name="wallet_transactions")
    op.drop_index("uq_payment_settlement", table_name="payments")
    op.drop_index("uq_payment_authority", table_name="payments")
    op.drop_table("checkout_requests")
    op.drop_column("payments", "settlement_id")
    op.drop_index("ix_orders_payment_deadline", table_name="orders")
    op.drop_column("orders", "payment_deadline")
    op.drop_column("orders", "duration_days")
