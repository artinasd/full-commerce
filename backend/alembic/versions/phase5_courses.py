"""Add course definitions, paid line snapshots and private student records.

Revision ID: phase5_courses
Revises: phase5_grocery
"""

import sqlalchemy as sa

from alembic import op

revision = "phase5_courses"
down_revision = "phase5_grocery"
branch_labels = None
depends_on = None


def _course():
    return sa.Column("course_id", sa.String(36), sa.ForeignKey("courses.id"), primary_key=True)


def _user():
    return sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), primary_key=True)


def _timestamp(name, *, nullable=False):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade():
    op.create_table(
        "courses",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("plans.id"), nullable=False, unique=True),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("instructor", sa.String(120), nullable=False),
        sa.Column("instructor_bio", sa.Text(), nullable=False),
        sa.Column("chapters", sa.JSON(), nullable=False),
        sa.Column("assessment", sa.JSON(none_as_null=True)),
        sa.Column("access_days", sa.Integer(), nullable=False),
        sa.Column("is_published", sa.Boolean(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
    )
    with op.batch_alter_table("order_lines") as batch:
        batch.add_column(sa.Column("course_id", sa.String(36)))
        batch.create_foreign_key("fk_order_lines_course_id", "courses", ["course_id"], ["id"])
        batch.create_index("ix_order_lines_course_id", ["course_id"])
    op.create_table(
        "course_enrollment_overrides",
        _course(),
        _user(),
        sa.Column("blocked", sa.Boolean(), nullable=False),
        _timestamp("updated_at"),
    )
    op.create_table(
        "course_progress",
        _course(),
        _user(),
        sa.Column("lesson_id", sa.String(36), primary_key=True),
        sa.Column("playback_seconds", sa.Integer(), nullable=False),
        _timestamp("completed_at", nullable=True),
        _timestamp("updated_at"),
    )
    op.create_table(
        "course_attempts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("course_id", sa.String(36), sa.ForeignKey("courses.id"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("lesson_id", sa.String(36), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("correct", sa.Integer(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        _timestamp("created_at"),
    )
    op.create_index(
        "ix_course_attempts_student_assessment", "course_attempts", ["course_id", "user_id", "lesson_id", "created_at"],
    )
    op.create_table(
        "course_certificates",
        _course(),
        _user(),
        sa.Column("number", sa.String(36), nullable=False, unique=True),
        sa.Column("course_title", sa.String(120), nullable=False),
        sa.Column("instructor", sa.String(120), nullable=False),
        sa.Column("student_name", sa.String(160), nullable=False),
        _timestamp("issued_at"),
    )
    op.create_table(
        "course_reviews",
        _course(),
        _user(),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        _timestamp("created_at"),
    )
    op.create_table(
        "course_questions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("course_id", sa.String(36), sa.ForeignKey("courses.id"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        _timestamp("created_at"),
    )
    op.create_index("ix_course_questions_course_created", "course_questions", ["course_id", "created_at"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM courses LIMIT 1")):
        raise RuntimeError("Restore a pre-Phase 5 snapshot to downgrade a populated course module")
    for table in (
        "course_questions", "course_reviews", "course_certificates", "course_attempts",
        "course_progress", "course_enrollment_overrides",
    ):
        op.drop_table(table)
    with op.batch_alter_table("order_lines") as batch:
        batch.drop_index("ix_order_lines_course_id")
        batch.drop_constraint("fk_order_lines_course_id", type_="foreignkey")
        batch.drop_column("course_id")
    op.drop_table("courses")
