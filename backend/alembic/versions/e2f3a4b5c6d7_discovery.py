"""Index live inventory and optionally accelerate normalized PostgreSQL text search."""

import sqlalchemy as sa

from alembic import op

revision = "e2f3a4b5c6d7"
down_revision = "e1f2a3b4c5d6"

# Frozen equivalents of the expressions used by app.services.discovery.
_TRANSLATE = "'۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يىكةأإآؤ\u200cـًٌٍَُِّْٰ\u200e\u200f', '01234567890123456789ییکهاااو '"
_SEARCH = {
    "products": "name || ' ' || tagline || ' ' || slug || ' ' || description",
    "plans": "name || ' ' || coalesce(sku, '') || ' ' || coalesce(barcode, '')",
    "attribute_values": "value",
    "variant_options": "value",
}


def upgrade():
    op.create_index("ix_inventory_plan_status_created", "inventory_items", ["plan_id", "status", "created_at"])
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("""
        DO $$ BEGIN
            CREATE EXTENSION IF NOT EXISTS pg_trgm;
        EXCEPTION WHEN insufficient_privilege OR undefined_file OR feature_not_supported THEN
            RAISE NOTICE 'pg_trgm unavailable. Using normalized substring search.';
        END $$;
    """)
    if op.get_bind().scalar(sa.text("SELECT to_regoperator('%>(text,text)') IS NOT NULL")):
        for table, expression in _SEARCH.items():
            op.execute(
                f"CREATE INDEX ix_discovery_{table}_trgm ON {table} "
                f"USING gin (lower(translate({expression}, {_TRANSLATE})) gin_trgm_ops)"
            )


def downgrade():
    op.drop_index("ix_inventory_plan_status_created", table_name="inventory_items")
    if op.get_bind().dialect.name == "postgresql":
        for table in _SEARCH:
            op.execute(f"DROP INDEX IF EXISTS ix_discovery_{table}_trgm")
        # Never remove the shared extension. Other applications may depend on it.

