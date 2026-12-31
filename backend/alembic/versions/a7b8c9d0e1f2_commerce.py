"""Preserve historical orders while adding variant delivery and per-unit settlement records."""

import sqlalchemy as sa

from alembic import op

revision = "a7b8c9d0e1f2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "digital_assets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("filename", sa.String(128), nullable=False),
        sa.Column("encrypted_payload", sa.Text(), nullable=False),
    )
    op.add_column("plans", sa.Column("sku", sa.String(80)))
    op.add_column("plans", sa.Column("fulfillment", sa.String(16), nullable=False, server_default="account"))
    op.add_column("plans", sa.Column("asset_id", sa.String(36)))
    op.execute("UPDATE plans SET sku = id")
    op.create_index("ix_plans_sku", "plans", ["sku"], unique=True)
    op.add_column("orders", sa.Column("is_cart", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "order_lines",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("order_id", sa.String(36), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("plans.id"), nullable=False),
        sa.Column("sku", sa.String(80)),
        sa.Column("product_name", sa.String(120)),
        sa.Column("plan_name", sa.String(160)),
        sa.Column("duration_days", sa.Integer()),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("amount_irr", sa.Integer(), nullable=False),
        sa.Column("fulfillment", sa.String(16), nullable=False),
        sa.Column("inventory_item_id", sa.String(36)),
        sa.Column("asset_id", sa.String(36), sa.ForeignKey("digital_assets.id")),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("refunded_at", sa.DateTime(timezone=True)),
        sa.Column("refund_reference", sa.String(160)),
        sa.UniqueConstraint("order_id", "position", name="uq_order_position"),
        sa.UniqueConstraint("refund_reference", name="uq_line_refund"),
    )
    op.create_index("ix_order_lines_plan_id", "order_lines", ["plan_id"])
    # Do not infer missing historic terms from today's catalog. Each old ID is unique.
    op.execute("""
        INSERT INTO order_lines (id, order_id, position, plan_id, product_name, plan_name,
            duration_days, currency, amount, amount_irr, fulfillment, inventory_item_id,
            status, delivered_at, expires_at)
        SELECT id, id, 1, plan_id, product_label, plan_label, duration_days, currency,
            CASE WHEN currency='USDT' THEN CAST(ROUND(amount_usdt * 100) AS BIGINT) ELSE amount_irr END,
            amount_irr, 'account', inventory_item_id, status, delivered_at, expires_at FROM orders
    """)
    mismatch = op.get_bind().scalar(sa.text("""
        SELECT count(*) FROM orders o LEFT JOIN order_lines l ON o.id=l.order_id
        WHERE l.id IS NULL OR l.plan_id<>o.plan_id OR l.amount_irr<>o.amount_irr
        OR l.currency<>o.currency OR l.status<>o.status
        OR COALESCE(l.inventory_item_id,'')<>COALESCE(o.inventory_item_id,'')
        OR (o.currency='USDT' AND l.amount<>ROUND(o.amount_usdt * 100))
    """))
    if mismatch:
        raise RuntimeError("Order history failed reconciliation")


def downgrade():
    db = op.get_bind()
    if (db.scalar(sa.text("SELECT count(*) FROM orders WHERE is_cart"))
            or db.scalar(sa.text("SELECT count(*) FROM plans WHERE fulfillment <> 'account' OR sku <> id"))
            or db.scalar(sa.text("SELECT count(*) FROM digital_assets"))):
        raise RuntimeError("Commerce data exists. Restore the pre-upgrade backup instead.")
    op.drop_table("order_lines")
    op.drop_column("orders", "is_cart")
    op.drop_index("ix_plans_sku", table_name="plans")
    for field in ("asset_id", "fulfillment", "sku"):
        op.drop_column("plans", field)
    op.drop_table("digital_assets")
