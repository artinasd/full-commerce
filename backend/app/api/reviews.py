from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from app.core.db import get_session
from app.core.deps import get_current_user, get_optional_user, permissions_for
from app.models import Product, Review, User
from app.models.experience import ReviewPhoto
from app.schemas.schemas import ProductReviewsOut, ReviewIn, ReviewOut
from app.services import experience
from app.services import reviews as review_service
from app.services.catalog import public_offer
from app.services.photos import optimize

router = APIRouter(prefix="/products/{slug}/reviews", tags=["reviews"])
MAX_REVIEW_PHOTO_BYTES = 3 * 1024 * 1024


async def _product(session: AsyncSession, slug: str) -> Product:
    product = await session.scalar(select(Product).where(Product.slug == slug, public_offer()))
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="محصول پیدا نشد")
    return product


@router.get("", response_model=ProductReviewsOut)
async def get_reviews(
    slug: str,
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    rating: int | None = Query(default=None, ge=1, le=5),
    verified: bool = False,
    with_photo: bool = False,
    session: AsyncSession = Depends(get_session),
    user: User | None = Depends(get_optional_user),
) -> ProductReviewsOut:
    product = await _product(session, slug)
    if with_photo and not experience.enabled():
        raise HTTPException(404, "Not found")
    items = await review_service.list_published(
        session, product.id, limit=limit, offset=offset, rating=rating, verified=verified, with_photo=with_photo
    )
    my_review = await review_service.get_my_review(session, user.id, product.id) if user else None
    photos = await review_service.photo_map(session, [*items, *([my_review] if my_review else [])])
    can_review = bool(user and (
        not experience.enabled() or await review_service.verified_order_id(session, user.id, product.id)
    ))
    return ProductReviewsOut(
        summary=await review_service.summary(session, product.id),
        items=[review_service.serialize_review(item, product=product, photo_ids=photos.get(item.id)) for item in items],
        can_review=can_review,
        my_review=review_service.serialize_review(
            my_review, product=product, user=user, photo_ids=photos.get(my_review.id)
        ) if my_review else None,
    )


@router.post("", response_model=ReviewOut)
async def submit_review(
    slug: str,
    payload: ReviewIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> ReviewOut:
    product = await _product(session, slug)
    review = await review_service.upsert_review(session, user, product, payload)
    photos = await review_service.photo_map(session, [review])
    return review_service.serialize_review(review, product=product, user=user, photo_ids=photos.get(review.id))


@router.post("/with-photos", response_model=ReviewOut, dependencies=[Depends(experience.require_experience)])
async def submit_review_photos(
    slug: str, request: Request,
    session: AsyncSession = Depends(get_session), user: User = Depends(get_current_user),
) -> ReviewOut:
    product = await _product(session, slug)
    if not await review_service.verified_order_id(session, user.id, product.id):
        raise HTTPException(403, "ثبت نظر برای خریدار تأییدشده امکان‌پذیر است")
    raw_len = request.headers.get("content-length")
    if raw_len is not None:
        if not raw_len.isdigit() or int(raw_len) > 10 * 1024 * 1024:
            raise HTTPException(413, "حجم مجموع فایل‌ها حداکثر ۱۰ مگابایت است")
    async with request.form(max_files=3, max_fields=1) as form:
        try:
            payload = ReviewIn.model_validate_json(form.get("review", ""))
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, "متن یا امتیاز نظر نامعتبر است") from exc
        images = []
        for upload in form.getlist("files"):
            if not isinstance(upload, UploadFile) or not upload.size or upload.size > MAX_REVIEW_PHOTO_BYTES:
                raise HTTPException(413, "اندازه هر عکس حداکثر ۳ مگابایت است")
            try:
                _, thumbnail = await run_in_threadpool(optimize, await upload.read())
            except ValueError as exc:
                raise HTTPException(422, "عکس نامعتبر است") from exc
            images.append(thumbnail)
    review = await review_service.upsert_review(session, user, product, payload, images=images)
    photos = await review_service.photo_map(session, [review])
    return review_service.serialize_review(review, product=product, user=user, photo_ids=photos.get(review.id))


@router.get("/photos/{photo_id}", dependencies=[Depends(experience.require_experience)])
async def show_review_photo(
    slug: str, photo_id: str, session: AsyncSession = Depends(get_session), user: User | None = Depends(get_optional_user),
) -> Response:
    query = select(ReviewPhoto.image).join(Review).join(Product).where(
        ReviewPhoto.id == photo_id, Product.slug == slug
    )
    if not (user and "marketing" in permissions_for(user)):
        status_filter = Review.status == review_service.PUBLISHED
        if user:
            status_filter = status_filter | (Review.user_id == user.id)
        query = query.where(public_offer(), status_filter)
    image = await session.scalar(query)
    if image is None:
        raise HTTPException(404, "عکس پیدا نشد")
    return Response(image, media_type="image/webp", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


@router.delete("/mine")
async def delete_my_review(
    slug: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    product = await _product(session, slug)
    if experience.enabled():
        await experience.customer_lock(session, user.id)
    review = await review_service.get_my_review(session, user.id, product.id)
    if review is not None:
        await review_service.delete_review(session, review)
        await session.commit()
    return {"ok": True}
