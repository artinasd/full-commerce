"""Privileged catalog API, separate from blog administration."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import require_permissions
from app.core.money import MAX_IRR
from app.models import CollectionProduct, Plan, Product, User
from app.schemas.commerce import Assignment, AttributeIn, BrandIn, BulkVariants, CategoryIn, CollectionIn
from app.services import audit
from app.services import merchandising as service
from app.services.catalog import visible_fulfillments
from app.services.publication import duplicate

router = APIRouter(tags=["catalog"])
admin = APIRouter(prefix="/admin/catalog", dependencies=[Depends(require_permissions("catalog"))])
Session = Annotated[AsyncSession, Depends(get_session)]
Staff = Annotated[User, Depends(require_permissions("catalog"))]


@router.get("/catalog/navigation")
async def navigation(session: Session):
    return await service.navigation(session)


@admin.get("")
async def definitions(session: Session):
    return await service.navigation(session, admin=True)


async def finish(session, staff, action, kind, uid, meta=None):
    audit.log(session, staff.id, action, entity=kind, entity_id=uid, meta=meta or {})
    try:
        await session.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "Duplicate value or catalog entry still in use") from exc
    if kind in service.MODELS:
        await service.invalidate()
    return {"id": uid}


async def save(session, staff, kind, payload):
    try:
        uid = await service.save_entry(session, kind, payload)
    except IntegrityError as exc:
        raise HTTPException(409, "Slug already in use") from exc
    return await finish(session, staff, "catalog_save", kind, uid)


@admin.put("/categories")
async def category(payload: CategoryIn, session: Session, staff: Staff):
    return await save(session, staff, "categories", payload)


@admin.put("/brands")
async def brand(payload: BrandIn, session: Session, staff: Staff):
    return await save(session, staff, "brands", payload)


@admin.put("/attributes")
async def attribute(payload: AttributeIn, session: Session, staff: Staff):
    return await save(session, staff, "attributes", payload)


@admin.put("/collections")
async def collection(payload: CollectionIn, session: Session, staff: Staff):
    return await save(session, staff, "collections", payload)


@admin.delete("/{kind}/{uid}")
async def remove(
    kind: str, uid: str, session: Session, staff: Staff, reassign: str | None = Query(None, max_length=36)
):
    await service.delete_entry(session, kind, uid, reassign)
    return await finish(session, staff, "catalog_delete", kind, uid, {"reassign": reassign})


async def product(session, pid, lock=False):
    row = await session.get(Product, pid, with_for_update=lock)
    if row is None:
        raise HTTPException(404, "Unknown product")
    return row


@admin.get("/products/{pid}")
async def metadata(pid: str, session: Session):
    row = await product(session, pid)
    caps = get_settings().store.commerce
    collections = (
        list(
            await session.scalars(
                select(CollectionProduct.collection_id).where(CollectionProduct.product_id == pid)
            )
        )
        if caps.collections
        else []
    )
    return {
        "collection_ids": collections,
        "costs": {
            p.id: p.cost_irr for p in row.plans if caps.variants and p.fulfillment in caps.fulfillments
        },
    }


@admin.put("/products/{pid}")
async def assign(pid: str, payload: Assignment, session: Session, staff: Staff):
    await service.assign(session, await product(session, pid, True), payload)
    return await finish(session, staff, "catalog_assign", "product", pid)


@admin.put("/products/{pid}/variants")
async def variants(pid: str, payload: BulkVariants, session: Session, staff: Staff):
    try:
        ids = await service.variants(session, await product(session, pid, True), payload)
    except IntegrityError as exc:
        raise HTTPException(409, "SKU or barcode already in use") from exc
    await finish(session, staff, "catalog_variants", "product", pid, {"count": len(ids)})
    return {"ids": ids}


class Publication(BaseModel):
    action: Literal["publish", "draft", "schedule", "archive", "restore"]
    publish_at: AwareDatetime | None = None


@admin.put("/products/{pid}/publication")
async def publication(pid: str, payload: Publication, session: Session, staff: Staff):
    row = await product(session, pid, True)
    if row.archived != (payload.action == "restore"):
        raise HTTPException(409, "وضعیت بایگانی تغییر کرده است. صفحه را تازه کنید.")
    if payload.action in {"publish", "schedule"}:
        if not any(p.is_active and p.fulfillment in visible_fulfillments() for p in row.plans):
            raise HTTPException(422, "ابتدا یک تنوع فعال با روش تحویل مجاز ثبت کنید.")
    row.publish_at = None
    if payload.action == "schedule":
        if not payload.publish_at or payload.publish_at <= datetime.now(UTC):
            raise HTTPException(422, "تاریخ و ساعت آینده را انتخاب کنید.")
        row.publish_at = payload.publish_at.astimezone(UTC)
    row.archived = payload.action == "archive"
    row.is_active = payload.action == "publish"
    return await finish(
        session,
        staff,
        "product_" + payload.action,
        "product",
        pid,
        {"publish_at": row.publish_at.isoformat() if row.publish_at else None},
    )


class Duplicate(BaseModel):
    slug: str = Field(min_length=2, max_length=80, pattern=r"^[\w-]+$")


@admin.post("/products/{pid}/duplicate")
async def duplicate_product(pid: str, payload: Duplicate, session: Session, staff: Staff):
    from app.services.storefront_urls import namespace_lock

    await namespace_lock(session)
    try:
        uid = await duplicate(session, await product(session, pid, True), payload.slug)
    except IntegrityError as exc:
        raise HTTPException(409, "این نشانی قبلاً ثبت شده است") from exc
    return await finish(session, staff, "product_duplicate", "product", uid, {"source": pid})


class Ordering(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=2000)


@admin.put("/categories/order")
async def order_categories(payload: Ordering, session: Session, staff: Staff):
    service.require("categories")
    tree = await service.lock_tree(session)
    first = tree.get(payload.ids[0])
    if (
        not first
        or len(set(payload.ids)) != len(payload.ids)
        or set(payload.ids) != {key for key, row in tree.items() if row.parent_id == first.parent_id}
    ):
        raise HTTPException(409, "همهٔ دسته‌های هم‌سطح را انتخاب کنید.")
    for position, key in enumerate(payload.ids):
        tree[key].sort_order = position
    return await finish(session, staff, "catalog_order", "categories", first.id, {"ids": payload.ids})


class PriceChange(BaseModel):
    id: str = Field(min_length=1, max_length=36)
    expected_irr: int = Field(strict=True, ge=0, le=MAX_IRR)
    price_irr: int = Field(strict=True, gt=0, le=MAX_IRR)


class PriceBatch(BaseModel):
    rows: list[PriceChange] = Field(min_length=1, max_length=250)


@admin.put("/prices")
async def prices(payload: PriceBatch, session: Session, staff: Staff):
    requested = {row.id: row for row in payload.rows}
    if len(requested) != len(payload.rows):
        raise HTTPException(422, "تنوع تکراری است.")
    allowed = get_settings().store.commerce.fulfillments
    locked = list(
        await session.scalars(
            select(Plan)
            .where(Plan.id.in_(requested), Plan.fulfillment.in_(allowed))
            .order_by(Plan.product_id, Plan.id)
            .with_for_update()
        )
    )
    if len(locked) != len(requested):
        raise HTTPException(422, "تنوع انتخاب شده در دسترس نیست.")
    for plan in locked:
        row = requested[plan.id]
        if plan.price_irr != row.expected_irr:
            raise HTTPException(409, "قیمت تغییر کرده است. صفحه را تازه و دوباره بررسی کنید.")
        plan.price_irr = row.price_irr
        audit.log(
            session,
            staff.id,
            "price_update",
            entity="plan",
            entity_id=plan.id,
            meta={"previous": row.expected_irr, "price": row.price_irr},
        )
    await session.commit()
    return {"updated": len(locked)}


router.include_router(admin)
