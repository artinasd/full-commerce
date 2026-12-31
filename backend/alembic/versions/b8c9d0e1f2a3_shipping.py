"""Private shipment details, per-unit shipping charges and returns."""
import sqlalchemy as sa

from alembic import op

revision = "b8c9d0e1f2a3"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "shipments",
        sa.Column("order_id", sa.String(36), sa.ForeignKey("orders.id"), primary_key=True),
        sa.Column("encrypted_details", sa.Text(), nullable=False),
        sa.Column("guest_digest", sa.String(64), unique=True),
        sa.Column("zone", sa.String(64), nullable=False),
        sa.Column("tax_bps", sa.Integer(), nullable=False),
        sa.Column("return_days", sa.Integer(), nullable=False),
    )
    for name in ("tax", "freight"):
        op.add_column("order_lines", sa.Column(name, sa.Integer(), server_default="0", nullable=False))
    for name, length in (("carrier", 80), ("tracking", 100), ("return_reason", 400), ("return_reply", 400)):
        op.add_column("order_lines", sa.Column(name, sa.String(length)))
    for name in ("shipped_at", "returned_at"):
        op.add_column("order_lines", sa.Column(name, sa.DateTime(timezone=True)))
    op.add_column("order_lines", sa.Column("restocked", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    db = op.get_bind()
    if db.scalar(sa.text("SELECT count(*) FROM shipments")) or db.scalar(
        sa.text("SELECT count(*) FROM plans WHERE fulfillment='physical'")
    ):
        raise RuntimeError("Physical products or shipments exist. Preserve them before rollback.")
    for name in ("restocked", "returned_at", "shipped_at", "return_reply", "return_reason",
                 "tracking", "carrier", "freight", "tax"):
        op.drop_column("order_lines", name)
    op.drop_table("shipments")
