"""Keep public eligibility on is_active and add private resumable imports."""

import sqlalchemy as sa

from alembic import op

revision = "f3a4b5c6d7e8"
down_revision = "f2a3b4c5d6e7"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("products", sa.Column("archived", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("products", sa.Column("publish_at", sa.DateTime(timezone=True)))
    op.add_column("products", sa.Column("seo_title", sa.String(160), server_default="", nullable=False))
    op.add_column("products", sa.Column("seo_description", sa.String(320), server_default="", nullable=False))
    op.create_index("ix_products_publish_at", "products", ["publish_at"])
    op.create_table(
        "import_batches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("errors", sa.Integer(), nullable=False),
        sa.Column("payload", sa.Text()),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, index=True),
    )


def downgrade():
    db = op.get_bind()
    if db.scalar(sa.text("SELECT 1 FROM import_batches LIMIT 1")) or db.scalar(sa.text(
        "SELECT 1 FROM products WHERE archived OR publish_at IS NOT NULL OR seo_title != '' OR seo_description != '' LIMIT 1"
    )):
        raise RuntimeError("Preserve import history and publication metadata. Restore a matching backup.")
    op.drop_table("import_batches")
    op.drop_index("ix_products_publish_at", table_name="products")
    for col in ("archived", "publish_at", "seo_title", "seo_description"):
        op.drop_column("products", col)
