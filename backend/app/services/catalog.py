from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Attribute, AttributeValue, Brand, Category, Plan, Product, ProductCategory
from app.models.models import new_id
from app.schemas.schemas import PlanOut, ProductOut
from app.services import checkout, courses, grocery, inventory, reviews, shipping
from app.services.storefront_urls import alias_target, namespace_lock


def visible_fulfillments() -> list[str]:
    return [
        kind for kind in get_settings().store.commerce.fulfillments if kind != "physical" or shipping.rules()
    ]


def public_offer():
    """Keep availability of product subresources consistent with discovery."""
    return and_(
        Product.is_active,
        Product.plans.any(and_(Plan.is_active, Plan.fulfillment.in_(visible_fulfillments()))),
    )


def visible_categories(categories: list[Category]) -> list[Category]:
    active = {c.id: c.parent_id for c in categories if c.is_active}

    def visible(key):
        seen = set()
        while key:
            if key not in active or key in seen:
                return False
            seen.add(key)
            key = active[key]
        return True

    return [c for c in categories if visible(c.id)]


async def link_brand(session: AsyncSession, product: Product) -> bool:
    """Adapt legacy free-text writes without changing the product identity."""
    name = product.brand.strip()[:60]
    if not name or not get_settings().store.commerce.brands:
        product.brand_id = None
        return False
    await namespace_lock(session)
    brand = await session.scalar(select(Brand).where(Brand.name == name).order_by(Brand.id))
    if brand:
        product.brand_id = brand.id
        return False
    slug = re.sub("[^a-z0-9]+", "-", name.lower()).strip("-") or new_id()
    if await alias_target(session, "brands", slug) or await session.scalar(select(Brand.id).where(Brand.slug == slug)):
        slug = new_id()
    product.brand_id = new_id()
    session.add(Brand(id=product.brand_id, name=name, slug=slug))
    await session.flush()
    return True


def fields(row):
    return {col.name: getattr(row, col.name) for col in row.__table__.columns}


async def serialize_products(
    session: AsyncSession, products: list[Product], *, include_inactive: bool = False
) -> list[ProductOut]:
    if not products:
        return []
    store = get_settings().store
    caps = store.commerce
    ids = [p.id for p in products]
    allowed = visible_fulfillments()
    categories, specs = defaultdict(list), defaultdict(dict)
    if caps.categories:
        for pid, cid in await session.execute(
            select(ProductCategory.product_id, ProductCategory.category_id).where(
                ProductCategory.product_id.in_(ids)
            )
        ):
            categories[pid].append(cid)
        if categories and not include_inactive:
            visible = {c.id for c in visible_categories(list(await session.scalars(select(Category))))}
            for pid in categories:
                categories[pid] = [cid for cid in categories[pid] if cid in visible]
    if caps.attributes:
        query = (
            select(AttributeValue, Attribute)
            .join(Attribute)
            .where(AttributeValue.product_id.in_(ids))
            .order_by(Attribute.sort_order, Attribute.name, AttributeValue.value)
        )
        for row, attr in await session.execute(query):
            spec = specs[row.product_id].setdefault(attr.id, dict(attribute=fields(attr), values=[]))
            spec["values"].append(row.value)
    brands = {}
    if caps.brands and (brand_ids := {p.brand_id for p in products if p.brand_id}):
        brands = {
            b.id: b.name
            for b in await session.scalars(select(Brand).where(Brand.id.in_(brand_ids)))
            if b.is_active or include_inactive
        }
    plan_ids = [plan.id for product in products for plan in product.plans]
    counts = await inventory.available_counts(session, plan_ids)
    grocery_counts = await grocery.variant_stock(
        session, [plan.id for product in products for plan in product.plans if plan.fulfillment == "physical"],
    )
    counts.update(grocery_counts)
    course_offers = await courses.offers(session, plan_ids)
    ratings = await reviews.rating_map(session, ids) if "reviews" in store.features else {}
    result: list[ProductOut] = []
    for product in products:
        plans = [
            PlanOut(
                id=plan.id,
                barcode=plan.barcode if caps.variants else None,
                options=(plan.options or {}) if caps.variants else {},
                swatches=(plan.swatches or {}) if caps.variants else {},
                weight_g=plan.weight_g if caps.variants else None,
                dimensions_mm=(plan.dimensions_mm or []) if caps.variants else [],
                photo_ids=[v for v in plan.photo_ids or [] if v in {p.id for p in product.photos}]
                if caps.variants
                else [],
                sku=plan.sku or plan.id,
                fulfillment=plan.fulfillment,
                grocery=plan.id in grocery_counts and grocery.enabled(),
                unlimited=plan.fulfillment == "download" and bool(plan.asset_id or plan.id in course_offers),
                course_id=course_offers[plan.id].id if plan.id in course_offers else None,
                sort_order=plan.sort_order,
                quote=checkout.quote(plan, cart_unit=plan.fulfillment != "account"),
                name=plan.name,
                duration_days=course_offers[plan.id].access_days if plan.id in course_offers else plan.duration_days,
                price_irr=plan.price_irr,
                price_usdt=plan.price_usdt,
                compare_at_price_irr=plan.compare_at_price_irr,
                is_active=plan.is_active,
                stock=(
                    int(bool(plan.asset_id or plan.id in course_offers))
                    if plan.fulfillment == "download" else counts.get(plan.id, 0)
                ),
            )
            for plan in product.plans
            if plan.fulfillment in caps.fulfillments
            and (include_inactive or (plan.is_active and plan.fulfillment in allowed))
        ]
        if (
            not include_inactive
            and not plans
            and any(p.fulfillment not in allowed or p.fulfillment == "physical" for p in product.plans)
        ):
            continue
        active_plans = [p for p in plans if p.stock > 0] or plans
        result.append(
            ProductOut(
                seo_title=product.seo_title,
                seo_description=product.seo_description,
                publish_at=product.publish_at.replace(tzinfo=UTC) if include_inactive and product.publish_at else None,
                archived=product.archived,
                photos=product.photos,
                photo_revision=product.photo_revision,
                id=product.id,
                slug=product.slug,
                name=product.name,
                brand=(brands.get(product.brand_id, "") if product.brand_id else product.brand)
                if caps.brands
                else "",
                brand_id=product.brand_id if product.brand_id in brands else None,
                category_ids=categories[product.id],
                specifications=list(specs[product.id].values()),
                tagline=product.tagline,
                description=product.description,
                features=list(product.features or []),
                accent=product.accent,
                sort_order=product.sort_order,
                is_active=product.is_active,
                plans=plans,
                stock=sum(p.stock for p in plans),
                min_price_irr=min((p.price_irr for p in active_plans), default=0),
                rating_average=ratings.get(product.id, (0, 0))[0],
                rating_count=ratings.get(product.id, (0, 0))[1],
            )
        )
    return result


async def editorial_products(session: AsyncSession, focus: list[str], related: int = 0) -> list[ProductOut]:
    """Fetch exact legacy comparison targets plus only the required suggestions."""
    order = Product.sort_order, Product.created_at, Product.id
    included = Product.slug.in_(focus)
    if related:
        candidates = select(Product.id).where(Product.is_active, ~included).order_by(*order).limit(related)
        included = included | Product.id.in_(candidates)
    rows = await session.scalars(select(Product).where(Product.is_active, included).order_by(*order))
    return await serialize_products(session, list(rows))
