"""Add opt-in physical product details, tracked inventory and receipt snapshots."""

import sqlalchemy as sa

from alembic import op

revision = "phase5_industry"
down_revision = "phase5_courses"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "industry_products",
        sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("industry", sa.String(16), nullable=False),
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column("revised_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column("inventory_items", sa.Column("batch_code", sa.String(100)))
    op.add_column("inventory_items", sa.Column("expires_on", sa.Date()))
    op.add_column("inventory_items", sa.Column("serial_number", sa.String(100)))
    op.create_index("ix_inventory_plan_status_expiry", "inventory_items", ["plan_id", "status", "expires_on"])
    op.create_index("uq_inventory_plan_serial", "inventory_items", ["plan_id", "serial_number"], unique=True)
    op.add_column("order_lines", sa.Column("industry_snapshot", sa.Text()))
    op.add_column("order_lines", sa.Column("production_status", sa.String(20)))
    op.create_table(
        "industry_delivery_quotes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("plans.id"), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("zone", sa.String(10), nullable=False),
        sa.Column("encrypted_location", sa.Text(), nullable=False),
        sa.Column("fee_irr", sa.BigInteger().with_variant(sa.Integer(), "sqlite")),
        sa.Column("method_id", sa.String(48)),
        sa.Column("order_id", sa.String(36), sa.ForeignKey("orders.id"), unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_industry_delivery_quotes_user_id", "industry_delivery_quotes", ["user_id"])


def downgrade() -> None:
    statements = (
        "SELECT 1 FROM industry_products LIMIT 1",
        "SELECT 1 FROM industry_delivery_quotes LIMIT 1",
        "SELECT 1 FROM inventory_items WHERE batch_code IS NOT NULL OR expires_on IS NOT NULL OR serial_number IS NOT NULL LIMIT 1",
        "SELECT 1 FROM order_lines WHERE industry_snapshot IS NOT NULL OR production_status IS NOT NULL LIMIT 1",
    )
    if any(op.get_bind().scalar(sa.text(stmt)) for stmt in statements):
        raise RuntimeError("Restore the pre-upgrade backup to remove populated industry records.")
    op.drop_table("industry_delivery_quotes")
    op.drop_column("order_lines", "production_status")
    op.drop_column("order_lines", "industry_snapshot")
    op.drop_index("uq_inventory_plan_serial", table_name="inventory_items")
    op.drop_index("ix_inventory_plan_status_expiry", table_name="inventory_items")
    for column in ("serial_number", "expires_on", "batch_code"):
        op.drop_column("inventory_items", column)
    op.drop_table("industry_products")
