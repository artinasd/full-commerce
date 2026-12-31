from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from app.core.db import get_session
from app.core.deps import get_optional_user, permissions_for, require_permissions
from app.models.models import Plan, Product, ProductPhoto, User, new_id
from app.schemas.schemas import PhotoOut
from app.services import audit
from app.services.catalog import public_offer
from app.services.photos import MAX_BYTES, optimize

router = APIRouter(tags=["photos"])


class Entry(BaseModel):
    id: str | None = None
    alt: str = Field(default="", max_length=180)


class Gallery(BaseModel):
    revision: int = Field(ge=0)
    photos: list[Entry] = Field(max_length=10)


@router.get("/photos/{photo_id}")
async def photo(
    photo_id: str, small: bool = False, user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_session),
):
    column = ProductPhoto.thumbnail if small else ProductPhoto.image
    query = select(column).join(Product).where(ProductPhoto.id == photo_id)
    if not (user and "catalog" in permissions_for(user)):
        query = query.where(public_offer())
    data = await session.scalar(query)
    if data is None:
        raise HTTPException(404, "Photo unavailable")
    return Response(data, media_type="image/webp", headers={"Cache-Control": "private, no-store"})


@router.put("/admin/products/{product_id}/photos", response_model=list[PhotoOut])
async def save_gallery(
    product_id: str, request: Request, admin: User = Depends(require_permissions("catalog")),
    session: AsyncSession = Depends(get_session),
):
    raw_len = request.headers.get("content-length")
    if raw_len is not None:
        if not raw_len.isdigit() or int(raw_len) > 12 * 1024 * 1024:
            raise HTTPException(413, "حجم مجموع تصاویر بیش از حد مجاز است")
    async with request.form(max_files=10, max_fields=1) as form:
        try:
            gallery = Gallery.model_validate_json(form.get("gallery", ""))
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, "Invalid gallery") from exc
        uploads = form.getlist("files")
        if len(uploads) != sum(item.id is None for item in gallery.photos):
            raise HTTPException(422, "Missing upload")
        images = []
        for upload in uploads:
            if not isinstance(upload, UploadFile) or not upload.size or upload.size > MAX_BYTES:
                raise HTTPException(413, "File size must be between 1 byte and 8 MiB")
            try:
                images.append(await run_in_threadpool(optimize, await upload.read()))
            except ValueError as exc:
                raise HTTPException(422, "Invalid photo") from exc

    # Claim the revision before reading the gallery, including when it is empty.
    result = await session.execute(update(Product).where(
        Product.id == product_id, Product.photo_revision == gallery.revision
    ).values(photo_revision=Product.photo_revision + 1))
    if result.rowcount != 1:
        raise HTTPException(409, "Reload the product before saving photos")
    existing = await session.scalars(select(ProductPhoto).where(ProductPhoto.product_id == product_id))
    unused = {row.id: row for row in existing}
    pending = iter(images)
    ordered = []
    for position, item in enumerate(gallery.photos):
        if item.id is None:
            image, thumbnail = next(pending)
            row = ProductPhoto(id=new_id(), product_id=product_id, image=image, thumbnail=thumbnail)
            session.add(row)
        else:
            row = unused.pop(item.id, None)
            if row is None:
                raise HTTPException(422, "Unknown or duplicate photo")
        row.position = position
        row.alt = item.alt.strip()
        ordered.append(row)
    if unused:
        for plan in await session.scalars(select(Plan).where(Plan.product_id == product_id).with_for_update()):
            if plan.photo_ids and unused.keys().intersection(plan.photo_ids):
                plan.photo_ids = [uid for uid in plan.photo_ids if uid not in unused]
    for row in unused.values():
        await session.delete(row)
    audit.log(session, admin.id, "gallery_update", entity="product", entity_id=product_id,
              meta={"count": len(ordered)})
    await session.commit()
    return ordered
