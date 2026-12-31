"""Store preferences, report event indexes. Historical money is unchanged."""
import sqlalchemy as sa

from alembic import op

revision = "f4a5b6c7d8e9"
down_revision = "f3a4b5c6d7e8"
branch_labels = None
depends_on = None

events = [("orders", "paid_at"), ("order_lines", "refunded_at"), ("payments", "verified_at")]


def upgrade():
    op.create_table("merchant_config",
                    sa.Column("profile", sa.String(48), primary_key=True),
                    sa.Column("logo_data", sa.LargeBinary, nullable=True),
                    sa.Column("revision", sa.Integer, nullable=False),
                    sa.Column("settings", sa.JSON, nullable=False))
    for table, field in events:
        op.create_index(f"ix_{table}_{field}", table, [field])


def downgrade():
    if op.get_bind().scalar(sa.text("select count(*) from merchant_config")):
        raise RuntimeError("Export merchant settings and clear the reviewed configuration before downgrade.")
    for table, field in reversed(events):
        op.drop_index(f"ix_{table}_{field}", table_name=table)
    op.drop_table("merchant_config")

