"""Storefront publishing, media and privacy-controlled measurement."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import require_permissions
from app.models import Order, OrderLine, Plan, Product, User
from app.models.models import new_id
from app.models.storefront import StorefrontDocument, StorefrontMedia, StorefrontMetric, StorefrontRevision
from app.services import audit, catalog, photos
from app.services.discovery import _public_products
from app.services.storefront import (
    Content,
    DocumentKey,
    Slug,
    active_version,
    public_document,
    public_documents,
    storefront_enabled,
)
from app.services.storefront_urls import SlugKind, alias_target, rename_slug


def require_storefront():
    if not storefront_enabled():
        raise HTTPException(404)


router = APIRouter(tags=["storefront"], dependencies=[Depends(require_storefront)])
url_router = APIRouter(tags=["storefront"])
Manager = Annotated[User, Depends(require_permissions("marketing"))]
Analyst = Annotated[User, Depends(require_permissions("analytics"))]
CatalogManager = Annotated[User, Depends(require_permissions("catalog"))]
Session = Annotated[AsyncSession, Depends(get_session)]


class UpdateDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=0)
    action: Literal["draft", "publish", "schedule", "restore", "cancel"]
    content: Content | None = None
    revision: int | None = Field(default=None, ge=1)
    publish_at: AwareDatetime | None = None


async def document_state(db: Session, key: DocumentKey) -> dict:
    document = await db.get(StorefrontDocument, key)
    if not document:
        return {"version": 0, "content": Content().model_dump(), "history": []}
    latest = await db.get(StorefrontRevision, (key, document.version))
    history = (await db.execute(select(
        StorefrontRevision.version, StorefrontRevision.action, StorefrontRevision.created_at,
    ).where(StorefrontRevision.key == key).order_by(StorefrontRevision.version.desc()).limit(50))).all()
    published = active_version(document)
    return {
        "version": document.version, "content": latest.content if latest else Content().model_dump(),
        "published": published, "scheduled": document.scheduled if document.scheduled != published else None,
        "publish_at": document.publish_at if document.scheduled != published else None,
        "history": [{"version": v, "action": a, "created_at": t} for v, a, t in history],
    }


@router.get("/storefront/pages")
async def page_index(db: Session):
    return [{"key": key, "index": content["seo"]["index"]} for key, content in await public_documents(db)]


@router.get("/storefront/pages/{key}")
async def read_page(key: DocumentKey, db: Session):
    page = await public_document(db, key)
    if page is None:
        raise HTTPException(404)
    return page


@router.get("/storefront/best-sellers")
async def best_sellers(db: Session, limit: Annotated[int, Field(ge=1, le=12)] = 4):
    totals = (
        select(Plan.product_id, func.count().label("units"))
        .join(OrderLine, OrderLine.plan_id == Plan.id)
        .join(Order, Order.id == OrderLine.order_id)
    ).where(Order.paid_at.is_not(None), Order.status.in_((
            "paid", "processing", "partially_shipped", "shipped", "delivered", "return_pending", "partially_refunded",
        )), OrderLine.refunded_at.is_(None),
    ).group_by(Plan.product_id).subquery()
    products = (await db.scalars(_public_products().join(totals, totals.c.product_id == Product.id)
                                 .order_by(totals.c.units.desc(), Product.id).limit(limit))).all()
    return await catalog.serialize_products(db, products)


@router.get("/admin/storefront/pages/{key}")
async def edit_page(key: DocumentKey, db: Session, actor: Manager):
    return await document_state(db, key)


async def validate_document(key: DocumentKey, data: Content, db: Session):
    store = get_settings().store
    theme = data.appearance.theme
    if theme and (store.classic or theme not in {store.theme, "mehr"}):
        raise HTTPException(422, "پوسته برای این فروشگاه در دسترس نیست")
    if key == "appearance" and (data.title or data.body or data.sections or data.seo != Content().seo):
        raise HTTPException(422, "چیدمان و منوها را در تنظیمات ظاهر وارد کنید")
    if key != "appearance" and data.appearance != Content().appearance:
        raise HTTPException(422, "تنظیمات ظاهر سند جداگانه دارد")
    if key not in {"home", "appearance"} and not data.title:
        raise HTTPException(422, "عنوان صفحه را وارد کنید")
    media_ids = {data.seo.image} if data.seo.image else set()
    catalog_sections = {"categories": store.commerce.categories, "brands": store.commerce.brands,
                        "collection": store.commerce.collections}
    for section in data.sections:
        if section.kind == "blog" and "blog" not in store.features:
            raise HTTPException(422, "مجله برای این فروشگاه فعال نیست")
        if section.visible and not catalog_sections.get(section.kind, True):
            raise HTTPException(422, "داده‌های کاتالوگ این بخش برای فروشگاه فعال نیست")
        for item in [section, *section.items]:
            if item.media:
                media_ids.add(item.media)
    if media_ids and set(await db.scalars(select(StorefrontMedia.id).where(
        StorefrontMedia.id.in_(media_ids)
    ))) != media_ids:
        raise HTTPException(422, "یک یا چند تصویر در کتابخانه موجود نیست")
    if len(data.model_dump_json().encode("utf-8")) > 196_608:
        raise HTTPException(413, "محتوای سند بیش از اندازه است")


@router.put("/admin/storefront/pages/{key}")
async def update_page(key: DocumentKey, payload: UpdateDocument, db: Session, actor: Manager):
    document = await db.get(StorefrontDocument, key, with_for_update=True)
    if (document.version if document else 0) != payload.version:
        raise HTTPException(409, "نسخهٔ جدیدی ذخیره شده است. صفحه را دوباره باز کنید.")
    if document is None:
        document = StorefrontDocument(key=key, version=0)
        db.add(document)

    now = datetime.now(UTC)
    if document.scheduled and active_version(document, now) == document.scheduled:
        document.published = document.scheduled
        document.scheduled = document.publish_at = None
    data = payload.content
    if payload.action in {"restore", "cancel"}:
        source = document.version if payload.action == "cancel" else payload.revision
        revision = await db.get(StorefrontRevision, (key, source)) if source else None
        if not revision:
            raise HTTPException(404, "نسخه پیدا نشد")
        data = Content.model_validate(revision.content)
    if data is None:
        raise HTTPException(422, "محتوای سند را وارد کنید")
    await validate_document(key, data, db)

    document.version += 1
    if payload.action == "publish":
        document.published = document.version
        document.scheduled = document.publish_at = None
    elif payload.action == "schedule":
        if not payload.publish_at or payload.publish_at <= now or payload.publish_at > now + timedelta(days=366):
            raise HTTPException(422, "زمان انتشار باید در یک سال آینده باشد")
        document.scheduled = document.version
        document.publish_at = payload.publish_at
    elif payload.action == "cancel":
        if document.scheduled is None:
            raise HTTPException(409, "انتشار زمان‌بندی‌شده‌ای وجود ندارد")
        document.scheduled = document.publish_at = None
    try:
        await db.flush()
        db.add(StorefrontRevision(
            key=key, version=document.version, content=data.model_dump(mode="json"), action=payload.action,
        ))
        audit.log(db, actor.id, "storefront_" + payload.action, entity="storefront", entity_id=key,
                  meta={"version": document.version})
        await db.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "نسخهٔ جدیدی ذخیره شده است. صفحه را دوباره باز کنید.") from exc
    return await document_state(db, key)


@router.get("/admin/storefront/media")
async def list_media(db: Session, actor: Manager, offset: Annotated[int, Field(ge=0, le=100_000)] = 0):
    rows = (await db.execute(select(StorefrontMedia.id, StorefrontMedia.alt).order_by(
        StorefrontMedia.created_at.desc(), StorefrontMedia.id).offset(offset).limit(60))).all()
    return [{"id": uid, "alt": alt} for uid, alt in rows]


@router.post("/admin/storefront/media", status_code=201)
async def upload_media(request: Request, db: Session, actor: Manager):
    raw_len = request.headers.get("content-length")
    if raw_len is not None:
        if not raw_len.isdigit() or int(raw_len) > 10 * 1024 * 1024:
            raise HTTPException(413, "حجم تصویر باید حداکثر ۸ مگابایت باشد")
    async with request.form(max_files=1, max_fields=1) as form:
        upload, alt = form.get("file"), form.get("alt", "")
        if not isinstance(upload, UploadFile) or not upload.size or upload.size > photos.MAX_BYTES:
            raise HTTPException(413, "حجم تصویر باید حداکثر ۸ مگابایت باشد")
        if not isinstance(alt, str) or len(alt) > 200:
            raise HTTPException(422, "متن جایگزین بیش از اندازه است")
        try:
            image, small = await run_in_threadpool(photos.optimize, await upload.read())
        except ValueError as exc:
            raise HTTPException(422, "قالب تصویر معتبر نیست") from exc
    row = StorefrontMedia(id=new_id(), alt=alt.strip(), image=image, thumbnail=small)
    db.add(row)
    audit.log(db, actor.id, "storefront_media_upload", entity="storefront_media", entity_id=row.id)
    await db.commit()
    return {"id": row.id, "alt": row.alt}


@router.get("/storefront/media/{uid}.webp")
async def media(uid: str, db: Session, small: bool = False):
    image = await db.scalar(select(StorefrontMedia.thumbnail if small else StorefrontMedia.image).where(
        StorefrontMedia.id == uid
    ))
    if not image:
        raise HTTPException(404)
    return Response(image, media_type="image/webp", headers={
        "Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff",
    })


@router.get("/storefront/media-text")
async def media_text(db: Session, ids: Annotated[str, Field(max_length=8192)]):
    keys = list(dict.fromkeys(ids.split(",")))
    rows = (await db.execute(select(StorefrontMedia.id, StorefrontMedia.alt).where(
        StorefrontMedia.id.in_(keys[:200])
    ))).all()
    return dict(rows)


class Metric(BaseModel):
    area: Literal["home", "catalog", "product", "cart", "content"]


@router.post("/storefront/metrics", status_code=204)
async def metric(request: Request, event: Metric, db: Session):
    if (request.headers.get("x-storefront-consent") != "yes"
            or request.headers.get("sec-gpc") == "1" or request.headers.get("dnt") == "1"):
        return
    appearance = await public_document(db, "appearance")
    if not appearance or not appearance["appearance"]["analytics"]:
        return
    from zoneinfo import ZoneInfo

    day = datetime.now(ZoneInfo(get_settings().store.timezone)).date()
    insert = sqlite_insert if db.bind.dialect.name == "sqlite" else pg_insert
    await db.execute(insert(StorefrontMetric).values(day=day, area=event.area, views=1).on_conflict_do_update(
        index_elements=[StorefrontMetric.day, StorefrontMetric.area], set_={"views": StorefrontMetric.views + 1},
    ))
    await db.commit()


@router.get("/admin/storefront/metrics")
async def traffic(db: Session, actor: Analyst):
    since = datetime.now(UTC).date() - timedelta(days=30)
    rows = (await db.scalars(select(StorefrontMetric).where(StorefrontMetric.day >= since).order_by(
        StorefrontMetric.day.desc(), StorefrontMetric.area,
    ))).all()
    return [{"day": row.day, "area": row.area, "views": row.views} for row in rows]


class RenameSlug(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current: str = Field(min_length=1, max_length=80)
    slug: Slug


@router.put("/admin/storefront/urls/{kind}")
async def rename(kind: SlugKind, payload: RenameSlug, db: Session, actor: CatalogManager):
    if kind != "products":
        from app.services.merchandising import require

        require(kind)
    uid = await rename_slug(db, kind, payload.current, payload.slug)
    audit.log(db, actor.id, "storefront_slug_rename", entity=kind, entity_id=uid,
              meta={"old": payload.current, "new": payload.slug})
    await db.commit()
    from app.services.merchandising import invalidate

    await invalidate()
    return {"id": uid, "slug": payload.slug}


@url_router.get("/storefront/urls/{kind}/{slug}")
async def redirect_target(kind: SlugKind, slug: str, db: Session):
    if not 1 <= len(slug) <= 80:
        raise HTTPException(404)
    uid = await alias_target(db, kind, slug)
    if uid:
        if kind == "products":
            target = await db.scalar(select(Product.slug).where(Product.id == uid, catalog.public_offer()))
        else:
            from app.services.merchandising import navigation

            target = next((entry["slug"] for entry in (await navigation(db))[kind] if entry["id"] == uid), None)
        if target:
            return {"slug": target}
    raise HTTPException(404)
