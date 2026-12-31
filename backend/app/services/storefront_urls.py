"""Keep prior storefront slugs reserved and resolve them directly to the current URL."""

from typing import Literal

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Brand, Category, Collection, Product, new_id
from app.models.storefront import StorefrontAlias

SlugKind = Literal["products", "categories", "brands", "collections"]
MODELS = {"products": Product, "categories": Category, "brands": Brand, "collections": Collection}


async def namespace_lock(db: AsyncSession):
    if db.bind.dialect.name == "postgresql":
        await db.execute(text("SELECT pg_advisory_xact_lock(584135204)"))


async def alias_target(db: AsyncSession, kind: SlugKind, slug: str) -> str | None:
    return await db.scalar(select(StorefrontAlias.target_id).where(
        StorefrontAlias.kind == kind, StorefrontAlias.slug == slug
    ))


async def reserve_new_slug(db: AsyncSession, kind: SlugKind, slug: str):
    await namespace_lock(db)
    if await alias_target(db, kind, slug):
        raise HTTPException(409, "این نشانی در تاریخچهٔ فروشگاه محفوظ است")


async def rename_slug(db: AsyncSession, kind: SlugKind, old: str, new: str) -> str:
    await namespace_lock(db)
    model = MODELS[kind]
    item = await db.scalar(select(model).where(model.slug == old).with_for_update())
    if not item:
        raise HTTPException(404, "نشانی فعلی پیدا نشد")
    if old == new:
        return item.id
    if await db.scalar(select(model.id).where(model.slug == new)):
        raise HTTPException(409, "این نشانی قبلاً استفاده شده است")
    alias = await db.scalar(select(StorefrontAlias).where(
        StorefrontAlias.kind == kind, StorefrontAlias.slug == new
    ))
    if alias:
        if alias.target_id != item.id:
            raise HTTPException(409, "این نشانی در تاریخچهٔ فروشگاه محفوظ است")
        await db.delete(alias)
    db.add(StorefrontAlias(id=new_id(), kind=kind, slug=old, target_id=item.id))
    item.slug = new
    if kind in {"categories", "brands"}:
        field = "category" if kind == "categories" else "brand"
        for collection in await db.scalars(select(Collection).with_for_update()):
            if collection.rules.get(field) == old:
                collection.rules = {**collection.rules, field: new}
    await db.flush()
    return item.id
