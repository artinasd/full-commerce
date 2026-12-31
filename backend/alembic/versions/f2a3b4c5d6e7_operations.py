"""Preserve historical allocations in the main warehouse. Unknown costs stay NULL."""

import sqlalchemy as sa

from alembic import op

revision = "f2a3b4c5d6e7"
down_revision = "f1a2b3c4d5e6"


def upgrade():
    op.add_column("plans", sa.Column("low_stock_threshold", sa.Integer))
    op.add_column(
        "inventory_items", sa.Column("warehouse_id", sa.String(36), server_default="main", nullable=False)
    )
    op.add_column("inventory_items", sa.Column("unit_cost_irr", sa.BigInteger))
    op.add_column("order_lines", sa.Column("cost_irr", sa.BigInteger))
    op.add_column("order_lines", sa.Column("replacement", sa.JSON))
    op.add_column("order_lines", sa.Column("replacement_item_id", sa.String(36)))
    op.add_column("order_lines", sa.Column("replacement_cost_irr", sa.BigInteger))
    op.create_table(
        "warehouses",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("address", sa.String(300), nullable=False),
    )
    op.create_table(
        "stock_movements",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("plans.id"), nullable=False, index=True),
        sa.Column("warehouse_id", sa.String(36), nullable=False),
        sa.Column("to_warehouse_id", sa.String(36)),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("quantity", sa.Integer, nullable=False),
        sa.Column("delta", sa.Integer, nullable=False),
        sa.Column("before_count", sa.Integer),
        sa.Column("order_id", sa.String(36)),
        sa.Column("reason", sa.String(300)),
        sa.Column("supplier", sa.String(160)),
        sa.Column("receipt", sa.String(100)),
        sa.Column("unit_cost_irr", sa.BigInteger),
        sa.Column("actor_id", sa.String(36)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, index=True),
    )
    op.create_table(
        "order_notes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("order_id", sa.String(36), sa.ForeignKey("orders.id"), nullable=False, index=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "payment_reconciliations",
        sa.Column("payment_id", sa.String(36), sa.ForeignKey("payments.id"), primary_key=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("evidence", sa.String(300), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""CREATE FUNCTION block_movement_edit() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'Inventory history is append-only'; END; $$""")
        op.execute("""CREATE TRIGGER movement_guard BEFORE UPDATE OR DELETE OR TRUNCATE ON stock_movements
                      FOR EACH STATEMENT EXECUTE FUNCTION block_movement_edit()""")
    else:
        for verb in ("UPDATE", "DELETE"):
            op.execute(f"""CREATE TRIGGER movement_guard_{verb} BEFORE {verb} ON stock_movements
                          BEGIN SELECT RAISE(ABORT, 'Inventory history is append-only'); END""")


def downgrade():
    for table in ("stock_movements", "warehouses", "order_notes", "payment_reconciliations"):
        if op.get_bind().scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1")):
            raise RuntimeError("Cannot discard operational history")
    if op.get_bind().scalar(
        sa.text(
            "SELECT 1 FROM order_lines WHERE cost_irr IS NOT NULL OR replacement_item_id IS NOT NULL LIMIT 1"
        )
    ) or op.get_bind().scalar(sa.text("SELECT 1 FROM plans WHERE low_stock_threshold IS NOT NULL LIMIT 1")):
        raise RuntimeError("Cannot discard cost snapshots, exchanges or thresholds")
    for table in ("stock_movements", "warehouses", "order_notes", "payment_reconciliations"):
        op.drop_table(table)
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION block_movement_edit()")
    op.drop_column("plans", "low_stock_threshold")
    for name in ("warehouse_id", "unit_cost_irr"):
        op.drop_column("inventory_items", name)
    for name in ("cost_irr", "replacement", "replacement_item_id", "replacement_cost_irr"):
        op.drop_column("order_lines", name)
