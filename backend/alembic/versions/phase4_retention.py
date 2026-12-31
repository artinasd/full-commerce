"""Add opt-in customer loyalty, consent and voucher ledgers."""

import sqlalchemy as sa

from alembic import context, op
from app.core.money import MoneyColumn

revision = "phase4_retention"
down_revision = "phase4_promotions"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "retention_settings",
        sa.Column("profile", sa.String(48), primary_key=True),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("settings", sa.JSON, nullable=False),
    )
    op.create_table(
        "retention_accounts",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("referrer_id", sa.String(36), sa.ForeignKey("users.id")),
        sa.Column("debt", sa.BigInteger, nullable=False),
        sa.Column("email_consent", sa.Boolean, nullable=False),
        sa.Column("sms_consent", sa.Boolean, nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_retention_accounts_referrer_id", "retention_accounts", ["referrer_id"])
    op.create_table(
        "retention_awards",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("order_id", sa.String(36), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("retained_irr", MoneyColumn, nullable=False),
        sa.Column("points", sa.Integer, nullable=False),
        sa.Column("remaining", sa.Integer, nullable=False),
        sa.Column("reversed", sa.Integer, nullable=False),
        sa.Column("expired", sa.Integer, nullable=False),
        sa.Column("spend_step_irr", MoneyColumn, nullable=False),
        sa.Column("earn_numerator", sa.Integer, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("order_id", "kind", name="uq_retention_order_award"),
    )
    op.create_index("ix_retention_awards_user_id", "retention_awards", ["user_id"])
    op.create_index("ix_retention_expiry", "retention_awards", ["expires_at", "user_id"])
    op.create_table(
        "retention_entries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("reference", sa.String(80), nullable=False),
        sa.Column("points", sa.Integer, nullable=False),
        sa.Column("amount_irr", MoneyColumn, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "kind", "reference", name="uq_retention_entry"),
    )
    op.create_index("ix_retention_activity", "retention_entries", ["user_id", "created_at"])
    op.create_table(
        "retention_vouchers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("digest", sa.String(64), nullable=False, unique=True),
        sa.Column("label", sa.String(80), nullable=False),
        sa.Column("amount_irr", MoneyColumn, nullable=False),
        sa.Column("recipient_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_retention_vouchers_recipient_id", "retention_vouchers", ["recipient_id"])


def downgrade():
    tables = ("retention_vouchers", "retention_entries", "retention_awards", "retention_accounts", "retention_settings")
    if not context.is_offline_mode():
        for table in tables:
            if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first():
                raise RuntimeError("Restore the pre-retention backup before downgrading a populated deployment")
    for table in tables:
        op.drop_table(table)
