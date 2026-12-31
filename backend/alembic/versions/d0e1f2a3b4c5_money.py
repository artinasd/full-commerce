"""Widen financial columns and retain purchased variant details."""

import sqlalchemy as sa

from alembic import op

revision = "d0e1f2a3b4c5"
down_revision = "c9d0e1f2a3b4"
branch_labels = None
depends_on = None

MONEY = {
    "users": ("wallet_balance",),
    "plans": ("price_irr", "compare_at_price_irr"),
    "orders": ("amount_irr", "discount_irr"),
    "order_lines": ("amount_irr", "tax", "freight"),
    "payments": ("amount",),
    "wallet_transactions": ("amount",),
    "referral_rewards": ("amount_irr",),
    "promo_codes": ("value",),
}


def _resize(target: str) -> None:
    # One rewrite per table. SQLite INTEGER has always been signed 64-bit.
    if op.get_bind().dialect.name == "postgresql":
        for table, columns in MONEY.items():
            clauses = ", ".join(f"ALTER COLUMN {column} TYPE {target}" for column in columns)
            op.execute(f"ALTER TABLE {table} {clauses}")


def upgrade() -> None:
    _resize("BIGINT")
    op.add_column("order_lines", sa.Column("barcode", sa.String(128)))
    op.add_column("order_lines", sa.Column("options", sa.JSON()))


def downgrade() -> None:
    db = op.get_bind()
    if db.scalar(sa.text("SELECT 1 FROM order_lines WHERE barcode IS NOT NULL OR options IS NOT NULL LIMIT 1")):
        raise RuntimeError("Cannot discard purchased variant snapshots")
    for table, columns in MONEY.items():
        overflow = " OR ".join(f"{col} NOT BETWEEN -2147483648 AND 2147483647" for col in columns)
        if db.scalar(sa.text(f"SELECT 1 FROM {table} WHERE {overflow} LIMIT 1")):
            raise RuntimeError(f"Cannot narrow historical financial values in {table}")
    _resize("INTEGER")
    op.drop_column("order_lines", "options")
    op.drop_column("order_lines", "barcode")
