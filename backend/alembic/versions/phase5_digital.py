"""Private files, resumable uploads, committed versions and audited download starts.

Revision ID: phase5_digital
Revises: phase4_storefront
"""

import sqlalchemy as sa

from alembic import context, op

revision = "phase5_digital"
down_revision = "phase4_storefront"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("plans", sa.Column("digital_access_days", sa.Integer()))
    op.create_table(
        "stored_files",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("filename", sa.String(128), nullable=False),
        sa.Column("content_type", sa.String(80), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("backend", sa.String(8), nullable=False),
        sa.Column("object_key", sa.String(36), unique=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "digital_uploads",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("plans.id", ondelete="SET NULL")),
        sa.Column("filename", sa.String(128), nullable=False),
        sa.Column("content_type", sa.String(80), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("offset_bytes", sa.BigInteger(), nullable=False),
        sa.Column("backend", sa.String(8), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("offset_bytes >= 0 AND offset_bytes <= size_bytes", name="ck_digital_upload_offset"),
    )
    op.create_index("ix_digital_uploads_actor_id", "digital_uploads", ["actor_id"])
    op.create_index("ix_digital_uploads_expires_at", "digital_uploads", ["expires_at"])
    op.create_table(
        "download_sets",
        sa.Column("asset_id", sa.String(36), sa.ForeignKey("digital_assets.id"), primary_key=True),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("plans.id", ondelete="SET NULL")),
        sa.Column("label", sa.String(80), nullable=False),
        sa.Column("download_limit", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("download_limit IS NULL OR download_limit > 0", name="ck_download_set_limit"),
    )
    op.create_index("ix_download_sets_plan_id", "download_sets", ["plan_id"])
    op.create_table(
        "download_set_files",
        sa.Column("asset_id", sa.String(36), sa.ForeignKey("download_sets.asset_id"), primary_key=True),
        sa.Column("file_id", sa.String(36), sa.ForeignKey("stored_files.id"), primary_key=True),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    op.create_table(
        "download_tickets",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("line_id", sa.String(36), sa.ForeignKey("order_lines.id"), nullable=False),
        sa.Column("file_id", sa.String(36), sa.ForeignKey("stored_files.id"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_download_tickets_entitlement", "download_tickets", ["line_id", "file_id", "started_at"])
    op.create_index("ix_download_tickets_expires_at", "download_tickets", ["expires_at"])
    op.create_index("ix_download_tickets_started_at", "download_tickets", ["started_at"])
    op.create_table(
        "license_fingerprints",
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("plans.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("digest", sa.String(64), primary_key=True),
    )


def downgrade():
    if context.is_offline_mode():
        raise RuntimeError("Digital goods downgrade requires an online emptiness check")
    connection = op.get_bind()
    tables = ("download_tickets", "download_set_files", "download_sets", "digital_uploads", "stored_files",
              "license_fingerprints")
    for table in tables:
        if connection.scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1")):
            raise RuntimeError("Digital goods data exists. Restore the matching pre-upgrade backup.")
    if connection.scalar(sa.text("SELECT 1 FROM plans WHERE digital_access_days IS NOT NULL LIMIT 1")):
        raise RuntimeError("License access policies exist. Restore the matching pre-upgrade backup.")
    for table in tables:
        op.drop_table(table)
    with op.batch_alter_table("plans") as batch:
        batch.drop_column("digital_access_days")
