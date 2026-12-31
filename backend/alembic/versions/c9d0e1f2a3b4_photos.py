"""Store optimized product photos and gallery revisions."""
import sqlalchemy as sa

from alembic import op

revision = "c9d0e1f2a3b4"
down_revision = "b8c9d0e1f2a3"


def upgrade():
    op.add_column("products", sa.Column("photo_revision", sa.Integer(), nullable=False, server_default="0"))
    op.create_table(
        "product_photos",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("alt", sa.String(180), nullable=False),
        sa.Column("image", sa.LargeBinary(), nullable=False),
        sa.Column("thumbnail", sa.LargeBinary(), nullable=False),
    )
    op.create_index("ix_product_photos_product_id", "product_photos", ["product_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM product_photos")):
        raise RuntimeError("Export and clear product photos before downgrade")
    op.drop_table("product_photos")
    op.drop_column("products", "photo_revision")
