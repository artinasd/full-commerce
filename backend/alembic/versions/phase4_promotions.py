"""Add cart campaigns and frozen per-order discount allocations.

Revision ID: phase4_promotions
Revises: g1a2b3c4d5e6
"""

import sqlalchemy as sa

from alembic import op

revision = "phase4_promotions"
down_revision = "g1a2b3c4d5e6"
branch_labels = None
depends_on = None
money = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade():
    op.create_table(
        "customer_carts",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("items", sa.JSON, nullable=False),
        sa.Column("saved", sa.JSON, nullable=False),
        sa.Column("merged_tokens", sa.JSON, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "promotion_campaigns",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("code", sa.String(40), unique=True),
        sa.Column("enabled", sa.Boolean, nullable=False),
        sa.Column("priority", sa.Integer, nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True)),
        sa.Column("ends_at", sa.DateTime(timezone=True)),
        sa.Column("rules", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "promotion_redemptions",
        sa.Column("campaign_id", sa.String(36), sa.ForeignKey("promotion_campaigns.id"), primary_key=True),
        sa.Column("order_id", sa.String(36), sa.ForeignKey("orders.id"), primary_key=True),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("code", sa.String(40)),
        sa.Column("merchandise_irr", money, nullable=False),
        sa.Column("freight_irr", money, nullable=False),
        sa.Column("allocations", sa.JSON, nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_promotion_redemptions_order", "promotion_redemptions", ["order_id"])
    op.add_column(
        "order_lines", sa.Column("campaign_discount_irr", money, server_default="0", nullable=False)
    )
    op.add_column("orders", sa.Column("encrypted_customer_note", sa.Text))


def downgrade():
    if not op.get_context().as_sql:
        for table in ("promotion_campaigns", "promotion_redemptions", "customer_carts"):
            if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).scalar() is not None:
                raise RuntimeError("Preserve campaign and cart data before restoring the pre-upgrade backup")
        if op.get_bind().execute(sa.text(
            "SELECT 1 FROM orders WHERE encrypted_customer_note IS NOT NULL LIMIT 1"
        )).scalar() is not None:
            raise RuntimeError("Preserve customer order notes before restoring the pre-upgrade backup")
    with op.batch_alter_table("orders") as batch:
        batch.drop_column("encrypted_customer_note")
    with op.batch_alter_table("order_lines") as batch:
        batch.drop_column("campaign_discount_irr")
    op.drop_index("ix_promotion_redemptions_order", table_name="promotion_redemptions")
    op.drop_table("promotion_redemptions")
    op.drop_table("promotion_campaigns")
    op.drop_table("customer_carts")
