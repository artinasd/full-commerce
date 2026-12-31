"""Invalidate sessions after account recovery."""

import sqlalchemy as sa

from alembic import op

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("orders", sa.Column("product_label", sa.String(120)))
    op.add_column("orders", sa.Column("plan_label", sa.String(160)))
    op.execute("UPDATE orders SET plan_label = (SELECT name FROM plans WHERE plans.id = orders.plan_id), "
               "product_label = (SELECT products.name FROM products JOIN plans ON products.id = plans.product_id "
               "WHERE plans.id = orders.plan_id)")
    op.add_column("users", sa.Column("session_version", sa.Integer(), server_default="0", nullable=False))


def downgrade():
    op.drop_column("orders", "product_label")
    op.drop_column("orders", "plan_label")
    op.drop_column("users", "session_version")
