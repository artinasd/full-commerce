from __future__ import annotations

from collections import defaultdict

from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Order, OrderLine, Plan, Product, Review, User
from app.models.experience import ReviewPhoto
from app.schemas.schemas import ReviewIn, ReviewOut, ReviewSummaryOut
from app.services import experience

PUBLISHED = "published"
HIDDEN = "hidden"
PENDING = "pending"


def serialize_review(
    review: Review, *, product: Product | None = None, user: User | None = None, photo_ids: list[str] | None = None
) -> ReviewOut:
    prod = product or review.product
    usr = user or review.user
    name = ((usr.first_name or "").strip() if usr else "") or ("Customer" if get_settings().store.english else "کاربر")
    return ReviewOut(
        id=review.id,
        product_id=review.product_id,
        product_name=prod.name if prod else "",
        product_slug=prod.slug if prod else "",
        user_name=name,
        rating=review.rating,
        title=review.title,
        body=review.body,
        is_verified=review.is_verified,
        status=review.status,
        created_at=review.created_at,
        photo_ids=photo_ids or [],
        merchant_response=review.merchant_response if experience.enabled() else None,
        merchant_responded_at=review.merchant_responded_at if experience.enabled() else None,
    )


async def photo_map(session: AsyncSession, reviews: list[Review]) -> dict[str, list[str]]:
    if not reviews or not experience.enabled():
        return {}
    rows = await session.execute(
        select(ReviewPhoto.review_id, ReviewPhoto.id).where(ReviewPhoto.review_id.in_([r.id for r in reviews]))
        .order_by(ReviewPhoto.position)
    )
    result = defaultdict(list)
    for review_id, photo_id in rows:
        result[review_id].append(photo_id)
    return result


async def rating_map(session: AsyncSession, product_ids: list[str]) -> dict[str, tuple[float, int]]:
    if not product_ids:
        return {}
    rows = (
        await session.execute(
            select(Review.product_id, func.avg(Review.rating), func.count(Review.id))
            .where(Review.product_id.in_(product_ids), Review.status == PUBLISHED)
            .group_by(Review.product_id)
        )
    ).all()
    return {product_id: (round(float(avg or 0), 1), int(count or 0)) for product_id, avg, count in rows}


async def summary(session: AsyncSession, product_id: str) -> ReviewSummaryOut:
    rows = (
        await session.execute(
            select(Review.rating, func.count(Review.id))
            .where(Review.product_id == product_id, Review.status == PUBLISHED)
            .group_by(Review.rating)
        )
    ).all()
    distribution = {str(star): 0 for star in range(1, 6)}
    total = 0
    weighted = 0
    for rating, count in rows:
        amount = int(count or 0)
        distribution[str(int(rating))] = amount
        total += amount
        weighted += int(rating) * amount
    average = round(weighted / total, 1) if total else 0
    return ReviewSummaryOut(average=average, count=total, distribution=distribution)


async def list_published(
    session: AsyncSession, product_id: str, *, limit: int = 20, offset: int = 0,
    rating: int | None = None, verified: bool = False, with_photo: bool = False,
) -> list[Review]:
    criteria = [Review.product_id == product_id, Review.status == PUBLISHED]
    if rating:
        criteria.append(Review.rating == rating)
    if verified:
        criteria.append(Review.is_verified.is_(True))
    if with_photo:
        criteria.append(select(ReviewPhoto.id).where(ReviewPhoto.review_id == Review.id).exists())
    rows = (
        await session.execute(
            select(Review)
            .where(*criteria)
            .order_by(Review.is_verified.desc(), Review.created_at.desc(), Review.id)
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    return list(rows)


async def get_my_review(session: AsyncSession, user_id: str, product_id: str) -> Review | None:
    return await session.scalar(select(Review).where(Review.user_id == user_id, Review.product_id == product_id))


async def verified_order_id(session: AsyncSession, user_id: str, product_id: str) -> str | None:
    query = (
        select(Order.id)
        .outerjoin(OrderLine, OrderLine.order_id == Order.id)
        .join(Plan, Plan.id == func.coalesce(OrderLine.plan_id, Order.plan_id))
        .where(
            Order.user_id == user_id,
            Plan.product_id == product_id,
            Order.status.in_(experience.CONFIRMED),
            OrderLine.refunded_at.is_(None),
        )
        .order_by(Order.created_at.desc())
        .limit(1)
    )
    if experience.enabled():
        query = query.where(
            Order.paid_at.is_not(None), OrderLine.returned_at.is_(None),
            or_(Order.is_cart.is_(False), OrderLine.id.is_not(None)),
        )
    return await session.scalar(query)


async def upsert_review(
    session: AsyncSession, user: User, product: Product, payload: ReviewIn, *, images: list[bytes] | None = None
) -> Review:
    enhanced = experience.enabled()
    if enhanced:
        await experience.customer_lock(session, user.id)
    review = await get_my_review(session, user.id, product.id)
    order_id = await verified_order_id(session, user.id, product.id)
    if enhanced and order_id is None:
        raise HTTPException(403, "ثبت نظر برای خریدار تأییدشده امکان‌پذیر است")
    if review is None:
        review = Review(
            product_id=product.id,
            user_id=user.id,
            order_id=order_id,
            rating=payload.rating,
            title=payload.title.strip(),
            body=payload.body.strip(),
            is_verified=order_id is not None,
            status=PENDING if enhanced else PUBLISHED,
        )
        session.add(review)
    else:
        review.rating = payload.rating
        review.title = payload.title.strip()
        review.body = payload.body.strip()
        review.order_id = order_id
        review.is_verified = order_id is not None
        if enhanced:
            review.status = PENDING
            review.merchant_response = None
            review.merchant_responded_at = None
    if images is not None:
        await session.flush()
        await session.execute(delete(ReviewPhoto).where(ReviewPhoto.review_id == review.id))
        session.add_all(
            ReviewPhoto(review_id=review.id, position=position, image=image)
            for position, image in enumerate(images)
        )
    await session.commit()
    refreshed = await session.scalar(select(Review).where(Review.id == review.id))
    return refreshed or review


async def delete_review(session: AsyncSession, review: Review) -> None:
    await session.execute(delete(ReviewPhoto).where(ReviewPhoto.review_id == review.id))
    await session.delete(review)
