"""Store customer wishlists, product relationships, questions and review photos.

Revision ID: phase4_experience
Revises: phase4_retention
"""

import sqlalchemy as sa

from alembic import op

revision = "phase4_experience"
down_revision = "phase4_retention"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reviews", sa.Column("merchant_response", sa.Text(), nullable=True))
    op.add_column("reviews", sa.Column("merchant_responded_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "experience_wishlist",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_experience_wishlist_owner_time", "experience_wishlist", ["user_id", "created_at"])
    op.create_table(
        "product_questions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('pending', 'published', 'hidden')", name="ck_product_questions_status"),
    )
    op.create_index("ix_product_questions_product_status_time", "product_questions", ["product_id", "status", "created_at"])
    op.create_index("ix_product_questions_status_time", "product_questions", ["status", "created_at"])
    op.create_index("ix_product_questions_user_time", "product_questions", ["user_id", "created_at"])
    op.create_table(
        "product_relationships",
        sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("related_id", sa.String(36), sa.ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("kind", sa.String(20), primary_key=True),
        sa.CheckConstraint("product_id <> related_id", name="ck_product_relationships_distinct"),
        sa.CheckConstraint("kind IN ('related', 'complementary')", name="ck_product_relationships_kind"),
    )
    op.create_index("ix_product_relationships_target", "product_relationships", ["related_id"])
    op.create_table(
        "review_photos",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("review_id", sa.String(36), sa.ForeignKey("reviews.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("image", sa.LargeBinary(), nullable=False),
    )
    op.create_index("ix_review_photos_review_position", "review_photos", ["review_id", "position"], unique=True)


def downgrade() -> None:
    conn = op.get_bind()
    tables = ("review_photos", "product_relationships", "product_questions", "experience_wishlist")
    if any(conn.scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1")) for table in tables) or conn.scalar(
        sa.text("SELECT 1 FROM reviews WHERE merchant_response IS NOT NULL OR status = 'pending' LIMIT 1")
    ):
        raise RuntimeError("Restore a pre-Phase 4 backup to downgrade populated customer experience data.")
    for table in tables:
        op.drop_table(table)
    op.drop_column("reviews", "merchant_responded_at")
    op.drop_column("reviews", "merchant_response")
