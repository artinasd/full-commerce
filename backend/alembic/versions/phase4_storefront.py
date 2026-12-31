"""Storefront publishing, media, redirects and aggregate analytics.

Revision ID: phase4_storefront
Revises: phase4_experience
"""

import sqlalchemy as sa

from alembic import context, op

revision = "phase4_storefront"
down_revision = "phase4_experience"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "storefront_documents",
        sa.Column("key", sa.String(24), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("published", sa.Integer()),
        sa.Column("scheduled", sa.Integer()),
        sa.Column("publish_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "storefront_revisions",
        sa.Column("key", sa.String(24), sa.ForeignKey("storefront_documents.key", ondelete="CASCADE"), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "storefront_media",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("alt", sa.String(200), nullable=False),
        sa.Column("image", sa.LargeBinary(), nullable=False),
        sa.Column("thumbnail", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "storefront_aliases",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("target_id", sa.String(36), nullable=False),
        sa.UniqueConstraint("kind", "slug", name="uq_storefront_alias_kind_slug"),
    )
    op.create_table(
        "storefront_metrics",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("area", sa.String(12), primary_key=True),
        sa.Column("views", sa.Integer(), nullable=False),
    )


def downgrade():
    if context.is_offline_mode():
        raise RuntimeError("Storefront downgrade requires an online emptiness check")
    connection = op.get_bind()
    tables = ("storefront_revisions", "storefront_documents", "storefront_media", "storefront_aliases", "storefront_metrics")
    for table in tables:
        if connection.scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1")):
            raise RuntimeError("Storefront data exists. Restore the matching pre-upgrade backup.")
    for table in tables:
        op.drop_table(table)
