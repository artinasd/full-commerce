from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.models import new_id, utcnow


class ExperienceItem(Base):
    __tablename__ = "experience_wishlist"
    __table_args__ = (Index("ix_experience_wishlist_owner_time", "user_id", "created_at"),)

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProductQuestion(Base):
    __tablename__ = "product_questions"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'published', 'hidden')", name="ck_product_questions_status"),
        Index("ix_product_questions_product_status_time", "product_id", "status", "created_at"),
        Index("ix_product_questions_status_time", "status", "created_at"),
        Index("ix_product_questions_user_time", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProductRelationship(Base):
    __tablename__ = "product_relationships"
    __table_args__ = (
        CheckConstraint("product_id <> related_id", name="ck_product_relationships_distinct"),
        CheckConstraint("kind IN ('related', 'complementary')", name="ck_product_relationships_kind"),
        Index("ix_product_relationships_target", "related_id"),
    )

    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    related_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), primary_key=True)


class ReviewPhoto(Base):
    __tablename__ = "review_photos"
    __table_args__ = (Index("ix_review_photos_review_position", "review_id", "position", unique=True),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    review_id: Mapped[str] = mapped_column(ForeignKey("reviews.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    image: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
