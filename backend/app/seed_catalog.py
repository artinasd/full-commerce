"""Optional development-only merchandising manifest. Do not overwrite edited records."""

import json

from sqlalchemy import select

from app.models import Attribute, Brand, Category, Collection
from app.schemas.commerce import Assignment, AttributeIn, BrandIn, CategoryIn, CollectionIn, Rules
from app.services.catalog import link_brand
from app.services.merchandising import assign, save_entry
from app.services.storefront_urls import alias_target


async def prepare_catalog(session, store):
    source = store.directory / "merchandising.json"
    if not source.exists():
        return None
    data = json.loads(source.read_text(encoding="utf-8"))
    caps = store.commerce

    async def ensure(model, kind, payload):
        existing = await session.scalar(select(model.id).where(model.slug == payload.slug))
        if not existing and kind != "attributes":
            prior = await alias_target(session, kind, payload.slug)
            existing = await session.scalar(select(model.id).where(model.id == prior)) if prior else None
        return existing or await save_entry(session, kind, payload)

    if caps.brands:
        for name, slug in data["brands"].items():
            await ensure(Brand, "brands", BrandIn(name=name, slug=slug))
    attributes, categories, templates = {}, {}, {}
    if caps.attributes:
        for i, (slug, name, kind, unit, choices, category, required) in enumerate(data["attributes"]):
            aid = await ensure(
                Attribute,
                "attributes",
                AttributeIn(
                    slug=slug,
                    name=name,
                    kind=kind,
                    unit=unit,
                    choices=choices,
                    group="ویژگی‌های محصول" if kind != "measurement" else "اندازه‌ها",
                    sort_order=i,
                ),
            )
            templates.setdefault(category, {})[aid] = required
            attributes[slug] = aid
    if caps.categories:
        for i, (slug, name, parent) in enumerate(data["categories"]):
            categories[slug] = await ensure(
                Category,
                "categories",
                CategoryIn(
                    slug=slug,
                    name=name,
                    sort_order=i,
                    parent_id=categories.get(parent),
                    template=templates.get(slug),
                    seo_title=name,
                    description=f"انتخاب و مقایسهٔ {name}",
                ),
            )
    featured = None
    if caps.collections:
        featured = await ensure(
            Collection, "collections", CollectionIn(slug="featured", name=data.get("featured_label", "پیشنهاد فروشگاه"))
        )
        await ensure(
            Collection,
            "collections",
            CollectionIn(slug="sale", name="تخفیف‌ها", rules=Rules(discount=True, available=True)),
        )
    return categories, attributes, featured


async def enrich_product(session, product, setup, extras):
    await link_brand(session, product)
    if setup is None:
        return
    session.add(product)
    await session.flush()
    categories, attributes, featured = setup
    specs = {
        attributes[k]: v if isinstance(v, list) else [v]
        for k, v in (extras["specs"] or {}).items()
        if k in attributes
    }
    await assign(
        session,
        product,
        Assignment(
            category_ids={categories[k] for k in extras["categories"] or []} if categories else None,
            specifications=specs if attributes else None,
            collection_ids={featured} if featured and extras["featured"] else None,
        ),
    )
