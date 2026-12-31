"""Transactional catalog mutations shared by staff APIs and development imports."""

import json
import logging
from collections import defaultdict

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.config import get_settings
from app.models import (
    Attribute,
    AttributeValue,
    Brand,
    Category,
    CategoryAttribute,
    Collection,
    CollectionProduct,
    Plan,
    Product,
    ProductCategory,
    VariantOption,
)
from app.models.models import new_id
from app.schemas.commerce import Assignment, BulkVariants, canonical_value
from app.services.catalog import fields, visible_categories

logger = logging.getLogger(__name__)

MODELS = {"categories": Category, "brands": Brand, "collections": Collection, "attributes": Attribute}


def require(key):
    if not getattr(get_settings().store.commerce, key):
        raise HTTPException(404, "Feature disabled")


def cache_key():
    store = get_settings().store
    # Do not use set iteration order in shared Redis keys across API processes.
    switches = "".join(str(int(getattr(store.commerce, key))) for key in MODELS)
    return f"catalog:nav:v1:{store.id}:{switches}"


async def invalidate():
    try:
        await cache.set(cache_key(), new_id(), ttl=3600)
    except RedisError:
        # The write already committed. Old navigation expires within two minutes.
        logger.warning("Catalog navigation invalidation failed", exc_info=True)


async def navigation(session, admin=False):
    key = cache_key()
    if not admin:
        try:
            version = await cache.get(key) or "initial"
            key += ":" + version
            if data := await cache.get(key):
                return json.loads(data)
        except RedisError:
            key = None
            logger.warning("Catalog navigation cache unavailable", exc_info=True)
    caps = get_settings().store.commerce
    result = {}
    for kind, model in MODELS.items():
        result[kind] = []
        if not getattr(caps, kind):
            continue
        rows = list(await session.scalars(select(model).order_by(model.sort_order, model.name, model.id)))
        if not admin:
            if model is Category:
                rows = visible_categories(rows)
            elif model is not Attribute:
                rows = [r for r in rows if r.is_active]
            if model is Collection:
                rows = [
                    r
                    for r in rows
                    if all(
                        k not in r.rules or r.rules[k] in {v["slug"] for v in result[group]}
                        for k, group in (("category", "categories"), ("brand", "brands"))
                    )
                ]
        for row in rows:
            data = fields(row)
            if not admin:
                data.pop("rules", None)
            result[kind].append(data)
    if admin and caps.categories and caps.attributes:
        templates = defaultdict(dict)
        for link in await session.scalars(select(CategoryAttribute)):
            templates[link.category_id][link.attribute_id] = link.required
        for row in result["categories"]:
            row["template"] = templates[row["id"]]
    if not admin and key:
        try:
            await cache.set(key, json.dumps(result), ttl=120)
        except RedisError:
            logger.warning("Catalog navigation cache write failed", exc_info=True)
    return result


async def lock_tree(session):
    # All hierarchy changes acquire locks in the same order, including competing moves.
    return {c.id: c for c in await session.scalars(select(Category).order_by(Category.id).with_for_update())}


def check_parent(tree, node, parent):
    seen = {node}
    while parent is not None:
        if parent in seen or parent not in tree:
            raise HTTPException(409, "Unknown parent or circular hierarchy")
        seen.add(parent)
        parent = tree[parent].parent_id


async def validate_template(session, category_id, template):
    require("attributes")
    valid = set(await session.scalars(select(Attribute.id).where(Attribute.id.in_(template))))
    if template.keys() - valid:
        raise HTTPException(422, "Unknown attribute")
    required = [k for k, v in template.items() if v]
    if required:
        missing = (
            select(ProductCategory.product_id)
            .join(Attribute, Attribute.id.in_(required))
            .where(
                ProductCategory.category_id == category_id,
                ~exists().where(
                    AttributeValue.product_id == ProductCategory.product_id,
                    AttributeValue.attribute_id == Attribute.id,
                ),
            )
        )
        if await session.scalar(missing.limit(1)):
            raise HTTPException(
                409, "Fill missing values on assigned products before making this field required"
            )
    await session.execute(delete(CategoryAttribute).where(CategoryAttribute.category_id == category_id))
    session.add_all(
        CategoryAttribute(category_id=category_id, attribute_id=k, required=v) for k, v in template.items()
    )


async def save_entry(session, kind, payload):
    from app.services.storefront_urls import namespace_lock, reserve_new_slug

    require(kind)
    model = MODELS[kind]
    if model is not Attribute:
        await namespace_lock(session)
        if not payload.id:
            await reserve_new_slug(session, kind, payload.slug)
    tree = await lock_tree(session) if model is Category else {}
    row = await session.get(model, payload.id, with_for_update=True) if payload.id else model(id=new_id())
    if not row:
        raise HTTPException(404, "Unknown entry")
    if payload.id and row.slug != payload.slug:
        raise HTTPException(409, "Published slugs are permanent")
    data = payload.model_dump(exclude={"id", "template"})
    if model is Category:
        check_parent(tree, row.id, payload.parent_id)
    elif model is Attribute and payload.id:
        if row.kind != payload.kind or row.unit != payload.unit or set(row.choices) - set(payload.choices):
            if await session.scalar(
                select(AttributeValue.product_id).where(AttributeValue.attribute_id == row.id).limit(1)
            ):
                raise HTTPException(
                    409, "Remove assigned values before changing the type, unit or existing choices"
                )
    elif model is Collection:
        rules = data["rules"] = payload.rules.model_dump(exclude_none=True)
        for field, target in (("brand", Brand), ("category", Category)):
            if field in rules:
                require("brands" if field == "brand" else "categories")
                if not await session.scalar(select(target.id).where(target.slug == rules[field])):
                    raise HTTPException(422, "Unknown collection rule")
        if rules and await session.scalar(
            select(CollectionProduct.product_id).where(CollectionProduct.collection_id == row.id).limit(1)
        ):
            raise HTTPException(409, "Unassign manual products before switching to rules")
    for k, v in data.items():
        setattr(row, k, v)
    session.add(row)
    await session.flush()
    if model is Category and payload.template is not None:
        await validate_template(session, row.id, payload.template)
    if model is Brand:
        await session.execute(update(Product).where(Product.brand_id == row.id).values(brand=row.name))
    return row.id


async def delete_entry(session, kind, uid, target=None):
    if kind not in MODELS:
        raise HTTPException(404, "Unknown catalog section")
    require(kind)
    model = MODELS[kind]
    tree = await lock_tree(session) if model is Category else {}
    row = await session.get(model, uid, with_for_update=True)
    if not row:
        raise HTTPException(404, "Unknown catalog entry")
    if model in (Category, Brand):
        key = "category" if model is Category else "brand"
        if any(c.rules.get(key) == row.slug for c in await session.scalars(select(Collection))):
            raise HTTPException(409, "Update collection rules before deletion")
    if model is Category:
        check_parent(tree, uid, target)
        assigned = select(ProductCategory.product_id).where(ProductCategory.category_id == uid)
        if target is None and (
            await session.scalar(assigned.limit(1)) or any(c.parent_id == uid for c in tree.values())
        ):
            raise HTTPException(409, "Choose a replacement for products and child categories")
        if target:
            missing = (
                select(ProductCategory.product_id)
                .join(CategoryAttribute, CategoryAttribute.category_id == target)
                .where(
                    ProductCategory.category_id == uid,
                    CategoryAttribute.required.is_(True),
                    ~exists().where(
                        AttributeValue.product_id == ProductCategory.product_id,
                        AttributeValue.attribute_id == CategoryAttribute.attribute_id,
                    ),
                )
            )
            if await session.scalar(missing.limit(1)):
                raise HTTPException(409, "Replacement requires additional specifications")
            already = select(ProductCategory.product_id).where(ProductCategory.category_id == target)
            await session.execute(
                delete(ProductCategory).where(
                    ProductCategory.category_id == uid, ProductCategory.product_id.in_(already)
                )
            )
            await session.execute(
                update(ProductCategory).where(ProductCategory.category_id == uid).values(category_id=target)
            )
            await session.execute(update(Category).where(Category.parent_id == uid).values(parent_id=target))
        await session.execute(delete(CategoryAttribute).where(CategoryAttribute.category_id == uid))
    elif model is Brand:
        if await session.scalar(select(Product.id).where(Product.brand_id == uid).limit(1)):
            raise HTTPException(409, "Reassign products before deleting this brand")
    elif model is Attribute:
        for cls in (AttributeValue, CategoryAttribute):
            if await session.scalar(select(cls.attribute_id).where(cls.attribute_id == uid).limit(1)):
                raise HTTPException(409, "Attribute still assigned")
    else:
        await session.execute(delete(CollectionProduct).where(CollectionProduct.collection_id == uid))
    await session.delete(row)


async def assign(session: AsyncSession, product: Product, payload: Assignment):
    if "brand_id" in payload.model_fields_set:
        require("brands")
        brand = await session.get(Brand, payload.brand_id) if payload.brand_id else None
        if payload.brand_id and not brand:
            raise HTTPException(422, "Invalid brand")
        product.brand_id = payload.brand_id
        product.brand = brand.name if brand else ""
    if payload.category_ids is not None:
        require("categories")
        ids = payload.category_ids
        if (
            set(
                await session.scalars(
                    select(Category.id).where(Category.id.in_(ids)).order_by(Category.id).with_for_update()
                )
            )
            != ids
        ):
            raise HTTPException(422, "Invalid category")
        await session.execute(delete(ProductCategory).where(ProductCategory.product_id == product.id))
        session.add_all(ProductCategory(product_id=product.id, category_id=k) for k in ids)
    if payload.collection_ids is not None:
        require("collections")
        ids = payload.collection_ids
        manual = {
            r.id
            for r in await session.scalars(select(Collection).where(Collection.id.in_(ids)).with_for_update())
            if not r.rules
        }
        if manual != ids:
            raise HTTPException(422, "Only manual collections can be assigned")
        await session.execute(delete(CollectionProduct).where(CollectionProduct.product_id == product.id))
        session.add_all(CollectionProduct(product_id=product.id, collection_id=k) for k in ids)
    if payload.specifications is not None:
        require("attributes")
        specs = payload.specifications
        attrs = {
            a.id: a
            for a in await session.scalars(select(Attribute).where(Attribute.id.in_(specs)).with_for_update())
        }
        if specs.keys() - attrs.keys():
            raise HTTPException(422, "Unknown specification")
        await session.execute(delete(AttributeValue).where(AttributeValue.product_id == product.id))
        for key, values in specs.items():
            attr = attrs[key]
            if len(values) > (200 if attr.kind == "multi" else 1):
                raise HTTPException(422, "Too many values")
            try:
                normalized = {canonical_value(attr, v) for v in values}
            except ValueError as exc:
                raise HTTPException(422, f"{attr.name} · {exc}") from exc
            session.add_all(
                AttributeValue(product_id=product.id, attribute_id=key, value=v) for v in normalized
            )
    await session.flush()
    caps = get_settings().store.commerce
    if caps.categories and caps.attributes:
        missing = (
            select(Attribute.name)
            .join(CategoryAttribute)
            .join(ProductCategory, ProductCategory.category_id == CategoryAttribute.category_id)
            .where(
                ProductCategory.product_id == product.id,
                CategoryAttribute.required.is_(True),
                ~exists().where(
                    AttributeValue.attribute_id == Attribute.id, AttributeValue.product_id == product.id
                ),
            )
        )
        if name := await session.scalar(missing.limit(1)):
            raise HTTPException(422, f"Required · {name}")


async def variants(session, product, payload: BulkVariants):
    require("variants")
    store = get_settings().store
    photos = {p.id for p in product.photos}
    plans = {p.id: p for p in product.plans}
    existing = [row.id for row in payload.rows if row.id]
    if len(set(existing)) != len(existing) or set(existing) - plans.keys():
        raise HTTPException(422, "Unknown or repeated variant")
    combos = {tuple(sorted(p.options.items())) for p in plans.values() if p.options and p.id not in existing}
    if existing:
        await session.execute(delete(VariantOption).where(VariantOption.plan_id.in_(existing)))
    result = []
    for row in payload.rows:
        plan = plans[row.id] if row.id else Plan(id=new_id())
        if row.product_id != product.id or row.fulfillment not in store.commerce.fulfillments:
            raise HTTPException(422, "Invalid product or fulfillment")
        if row.id and plan.fulfillment != row.fulfillment:
            raise HTTPException(409, "Fulfillment cannot change")
        if store.currency == "USDT" and row.price_usdt <= 0:
            raise HTTPException(422, "This profile requires a token price")
        if set(row.photo_ids) - photos:
            raise HTTPException(422, "Photos must belong to this product")
        if row.options:
            combo = tuple(sorted(row.options.items()))
            if combo in combos:
                raise HTTPException(409, "Duplicate variant combination")
            combos.add(combo)
        row.sku = row.sku or plan.sku or plan.id
        for k, v in row.model_dump(exclude={"id"}).items():
            setattr(plan, k, v)
        session.add(plan)
        result.append(plan)
    await session.flush()
    session.add_all(
        VariantOption(plan_id=p.id, axis=k, value=v) for p in result for k, v in p.options.items()
    )
    return [p.id for p in result]
