"""Retail taxonomy, specifications and plan extensions. Existing IDs stay in place."""

import re
import uuid

import sqlalchemy as sa

from alembic import op

revision = "e1f2a3b4c5d6"
down_revision = "d0e1f2a3b4c5"


def key(name, target, cascade=False):
    return sa.Column(
        name,
        sa.String(36),
        sa.ForeignKey(target + ".id", ondelete="CASCADE" if cascade else None),
        primary_key=True,
    )


def field(name, kind):
    return sa.Column(name, kind, nullable=False)


def identity(size=120):
    return [
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("slug", sa.String(80), unique=True, nullable=False),
        field("name", sa.String(size)),
        field("sort_order", sa.Integer),
    ]


def upgrade():
    for table, extras in (
        ("brands", []),
        ("categories", [sa.Column("parent_id", sa.String(36), sa.ForeignKey("categories.id"))]),
        ("collections", [field("rules", sa.JSON)]),
    ):
        op.create_table(
            table,
            *identity(),
            field("is_active", sa.Boolean),
            field("description", sa.Text),
            field("image", sa.String(512)),
            field("icon", sa.String(512)),
            field("seo_title", sa.String(160)),
            field("seo_description", sa.String(320)),
            *extras,
        )
    op.create_index("ix_categories_parent_id", "categories", ["parent_id"])
    with op.batch_alter_table("products") as batch:
        batch.add_column(sa.Column("brand_id", sa.String(36)))
        batch.create_foreign_key("fk_products_brand", "brands", ["brand_id"], ["id"])
        batch.create_index("ix_products_brand_id", ["brand_id"])
    with op.batch_alter_table("plans") as batch:
        batch.add_column(sa.Column("barcode", sa.String(80)))
        batch.create_unique_constraint("uq_plan_barcode", ["barcode"])
        batch.add_column(sa.Column("cost_irr", sa.BigInteger))
        batch.add_column(sa.Column("weight_g", sa.Integer))
        for column in ("dimensions_mm", "options", "swatches", "photo_ids"):
            batch.add_column(sa.Column(column, sa.JSON))
    op.create_table(
        "attributes",
        *identity(100),
        field("kind", sa.String(20)),
        field("group", sa.String(80)),
        field("unit", sa.String(32)),
        field("choices", sa.JSON),
        *(field(name, sa.Boolean) for name in ("filterable", "searchable", "comparable")),
    )
    op.create_table(
        "product_categories", key("product_id", "products", True), key("category_id", "categories")
    )
    op.create_index("ix_product_categories_category_id", "product_categories", ["category_id"])
    op.create_table(
        "collection_products", key("product_id", "products", True), key("collection_id", "collections", True)
    )
    op.create_index("ix_collection_products_collection_id", "collection_products", ["collection_id"])
    op.create_table(
        "category_attributes",
        key("category_id", "categories", True),
        key("attribute_id", "attributes"),
        field("required", sa.Boolean),
    )
    op.create_table(
        "attribute_values",
        key("product_id", "products", True),
        key("attribute_id", "attributes"),
        sa.Column("value", sa.String(240), primary_key=True),
    )
    op.create_index("ix_attr_value_product", "attribute_values", ["attribute_id", "value", "product_id"])
    op.create_table(
        "variant_options",
        key("plan_id", "plans", True),
        sa.Column("axis", sa.String(60), primary_key=True),
        field("value", sa.String(80)),
    )
    op.create_index("ix_option_axis_value", "variant_options", ["axis", "value", "plan_id"])
    db = op.get_bind()
    used = set()
    for name in db.scalars(
        sa.text("SELECT DISTINCT brand FROM products WHERE brand <> '' ORDER BY brand")
    ).all():
        uid = str(uuid.uuid4())
        slug = re.sub("[^a-z0-9]+", "-", name.lower()).strip("-") or uid
        if slug in used:
            slug = uid
        used.add(slug)
        db.execute(
            sa.text("""INSERT INTO brands
            (id,slug,name,sort_order,is_active,description,image,icon,seo_title,seo_description)
            VALUES (:uid,:slug,:name,0,true,'','','','','')"""),
            dict(uid=uid, slug=slug, name=name),
        )
        db.execute(sa.text("UPDATE products SET brand_id=:uid WHERE brand=:name"), dict(uid=uid, name=name))


def downgrade():
    db = op.get_bind()
    if db.scalar(sa.text("""
        SELECT count(*) FROM brands b WHERE b.sort_order <> 0 OR NOT b.is_active
        OR b.description <> '' OR b.image <> '' OR b.icon <> ''
        OR b.seo_title <> '' OR b.seo_description <> ''
        OR NOT EXISTS (SELECT 1 FROM products p WHERE p.brand_id=b.id AND p.brand=b.name)
    """)):
        raise RuntimeError("Export and clear custom brands before downgrading")
    for table in ("categories", "collections", "attributes", "variant_options"):
        if db.scalar(sa.text(f"SELECT count(*) FROM {table}")):
            raise RuntimeError("Export and clear catalog metadata before downgrading")
    if db.scalar(
        sa.text("""SELECT count(*) FROM plans WHERE barcode IS NOT NULL OR cost_irr IS NOT NULL
                         OR weight_g IS NOT NULL OR options IS NOT NULL OR photo_ids IS NOT NULL
                         OR dimensions_mm IS NOT NULL OR swatches IS NOT NULL""")
    ):
        raise RuntimeError("Export and clear variant data before downgrading")
    for table in (
        "variant_options",
        "attribute_values",
        "category_attributes",
        "collection_products",
        "product_categories",
        "attributes",
    ):
        op.drop_table(table)
    with op.batch_alter_table("plans") as batch:
        batch.drop_constraint("uq_plan_barcode", type_="unique")
        for column in (
            "dimensions_mm",
            "options",
            "swatches",
            "photo_ids",
            "weight_g",
            "cost_irr",
            "barcode",
        ):
            batch.drop_column(column)
    with op.batch_alter_table("products") as batch:
        batch.drop_constraint("fk_products_brand", type_="foreignkey")
        batch.drop_index("ix_products_brand_id")
        batch.drop_column("brand_id")
    for table in ("categories", "collections", "brands"):
        op.drop_table(table)
