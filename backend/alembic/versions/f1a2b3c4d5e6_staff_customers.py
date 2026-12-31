"""Preserve existing administrators as owners and add private customer data."""
import sqlalchemy as sa

from alembic import op

revision = "f1a2b3c4d5e6"
down_revision = "e2f3a4b5c6d7"


def upgrade():
    op.add_column("users", sa.Column("staff_role", sa.String(36)))
    op.create_index("ix_users_staff_role", "users", ["staff_role"])
    op.add_column("users", sa.Column("tags", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("users", sa.Column("phone_verified", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("encrypted_addresses", sa.Text()))
    op.create_table(
        "staff_roles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(60), nullable=False, unique=True),
        sa.Column("permissions", sa.JSON(), nullable=False),
    )
    op.create_table(
        "staff_invitations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("role", sa.String(36), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("emailed", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "customer_notes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("customer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("encrypted_note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_customer_notes_customer_id", "customer_notes", ["customer_id"])


def downgrade():
    db = op.get_bind()
    if any(db.scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1"))
           for table in ["customer_notes", "staff_roles", "staff_invitations"]) or db.scalar(sa.text(
        "SELECT 1 FROM users WHERE staff_role IS NOT NULL OR phone_verified OR "
        "CAST(tags AS TEXT) <> '[]' OR encrypted_addresses IS NOT NULL LIMIT 1"
    )):
        raise RuntimeError("Rollback would discard private data or grant restricted staff owner privileges")
    for table in ["customer_notes", "staff_invitations", "staff_roles"]:
        op.drop_table(table)
    op.drop_index("ix_users_staff_role", table_name="users")
    for column in ["staff_role", "tags", "phone_verified", "encrypted_addresses"]:
        op.drop_column("users", column)
