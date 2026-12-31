"""Add optional grocery variant quantities, lots and picked order approvals.

Revision ID: phase5_grocery
Revises: phase5_digital
"""

import sqlalchemy as sa

from alembic import op

revision = "phase5_grocery"
down_revision = "phase5_digital"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "grocery_variants",
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("plans.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("unit", sa.String(4), nullable=False),
        sa.Column("minimum", sa.Integer(), nullable=False),
        sa.Column("maximum", sa.Integer(), nullable=False),
        sa.Column("increment", sa.Integer(), nullable=False),
        sa.CheckConstraint("unit IN ('kg','l','each')", name="ck_grocery_variant_unit"),
        sa.CheckConstraint(
            "increment > 0 AND minimum >= increment AND maximum >= minimum", name="ck_grocery_variant_quantity",
        ),
    )
    op.create_table(
        "grocery_batches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("grocery_variants.plan_id"), nullable=False),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("expires_on", sa.Date()),
        sa.Column("received", sa.Integer(), nullable=False),
        sa.Column("remaining", sa.Integer(), nullable=False),
        sa.Column("quarantined", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("received > 0 AND remaining >= 0 AND remaining <= received", name="ck_grocery_batch_quantity"),
    )
    op.create_index("ix_grocery_batch_fefo", "grocery_batches", ["plan_id", "expires_on", "id"])
    op.create_table(
        "grocery_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("order_id", sa.String(36), sa.ForeignKey("orders.id"), unique=True),
        sa.Column("requested", sa.JSON(), nullable=False),
        sa.Column("proposal", sa.JSON()),
        sa.Column("substitutes", sa.Boolean(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("courier", sa.String(80)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "state IN ('requested','picked','approved','ordered','packed','shipped','delivered','expired','cancelled')",
            name="ck_grocery_request_state",
        ),
    )
    op.create_index("ix_grocery_request_owner", "grocery_requests", ["user_id", "created_at"])
    op.create_index("ix_grocery_request_expiry", "grocery_requests", ["state", "expires_at"])
    op.create_table(
        "grocery_allocations",
        sa.Column(
            "request_id", sa.String(36), sa.ForeignKey("grocery_requests.id", ondelete="CASCADE"), primary_key=True,
        ),
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("grocery_batches.id"), primary_key=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_grocery_allocation_quantity"),
    )
    op.create_index("ix_grocery_allocations_batch_id", "grocery_allocations", ["batch_id"])


def downgrade() -> None:
    if not op.get_context().as_sql:
        for table in ("grocery_variants", "grocery_requests"):
            if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first():
                raise RuntimeError("Restore a pre-Phase 5 backup before downgrading populated grocery tables")
    for table in ("grocery_allocations", "grocery_requests", "grocery_batches", "grocery_variants"):
        op.drop_table(table)
