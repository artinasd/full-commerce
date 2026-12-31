"""Scheduling changes sale eligibility through the same gate as legacy checkout."""

from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import undefer

from app.core.config import get_settings
from app.models import (
    AttributeValue,
    CollectionProduct,
    ImportBatch,
    Plan,
    Product,
    ProductCategory,
    VariantOption,
)
from app.models.models import ProductPhoto, new_id
from app.services import audit
from app.services.catalog import visible_fulfillments
from app.services.storefront_urls import reserve_new_slug


async def publish_due(session):
    now = datetime.now(UTC)
    await session.execute(
        update(ImportBatch)
        .where(ImportBatch.created_at < now - timedelta(days=7), ImportBatch.payload.is_not(None))
        .values(status="expired", payload=None, revision=ImportBatch.revision + 1)
    )
    candidates = (
        select(Product.id)
        .where(
            ~Product.archived,
            ~Product.is_active,
            Product.publish_at <= now,
            Product.plans.any(Plan.is_active & Plan.fulfillment.in_(visible_fulfillments())),
        )
        .order_by(Product.publish_at, Product.id)
        .limit(100)
        .with_for_update(skip_locked=True)
    )
    ids = list(await session.scalars(candidates))
    if ids:
        published = await session.scalars(
            update(Product)
            .where(Product.id.in_(ids), ~Product.archived, Product.publish_at <= now)
            .values(is_active=True, publish_at=None)
            .returning(Product.id)
        )
        for pid in published:
            audit.log(session, None, "scheduled_publication", entity="product", entity_id=pid)
    await session.commit()
    return len(ids)


async def duplicate(session, original: Product, slug: str):
    """Do not copy stock, protected downloads, barcodes, or merchant SKUs."""
    caps = get_settings().store.commerce
    await reserve_new_slug(session, "products", slug)
    if await session.scalar(select(Product.id).where(Product.slug == slug)):
        raise HTTPException(409, "این نشانی قبلاً ثبت شده است")
    pid = new_id()
    product = Product(
        id=pid,
        slug=slug,
        name=(original.name[:113] + " (کپی)"),
        is_active=False,
        tagline=original.tagline,
        description=original.description,
        features=original.features,
        accent=original.accent,
        sort_order=original.sort_order,
        seo_title=original.seo_title,
        seo_description=original.seo_description,
        brand=original.brand if caps.brands else "",
        brand_id=original.brand_id if caps.brands else None,
    )
    session.add(product)
    await session.flush()
    for model, enabled, keys in (
        (ProductCategory, caps.categories, ["category_id"]),
        (CollectionProduct, caps.collections, ["collection_id"]),
        (AttributeValue, caps.attributes, ["attribute_id", "value"]),
    ):
        if enabled:
            for link in await session.scalars(select(model).where(model.product_id == original.id)):
                session.add(model(product_id=pid, **{k: getattr(link, k) for k in keys}))
    photos = {}
    for photo in await session.scalars(
        select(ProductPhoto)
        .where(ProductPhoto.product_id == original.id)
        .options(undefer(ProductPhoto.image), undefer(ProductPhoto.thumbnail))
    ):
        photos[photo.id] = new_id()
        session.add(
            ProductPhoto(
                id=photos[photo.id],
                product_id=pid,
                position=photo.position,
                alt=photo.alt,
                image=photo.image,
                thumbnail=photo.thumbnail,
            )
        )
    for plan in original.plans:
        if plan.fulfillment not in caps.fulfillments:
            continue
        uid = new_id()
        variant = Plan(
            id=uid,
            product_id=pid,
            sku=uid,
            name=plan.name,
            fulfillment=plan.fulfillment,
            duration_days=plan.duration_days,
            price_irr=plan.price_irr,
            price_usdt=plan.price_usdt,
            compare_at_price_irr=plan.compare_at_price_irr,
            is_active=plan.is_active,
            sort_order=plan.sort_order,
            low_stock_threshold=plan.low_stock_threshold,
            cost_irr=plan.cost_irr,
            weight_g=plan.weight_g,
            dimensions_mm=plan.dimensions_mm,
            options=plan.options if caps.variants else None,
            swatches=plan.swatches if caps.variants else None,
            photo_ids=[photos[k] for k in plan.photo_ids or [] if k in photos] if caps.variants else None,
        )
        session.add(variant)
        await session.flush()
        for axis, value in (variant.options or {}).items():
            session.add(VariantOption(plan_id=uid, axis=axis, value=value))
    return pid
