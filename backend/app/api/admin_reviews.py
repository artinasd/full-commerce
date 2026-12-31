from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.deps import require_permissions
from app.models import Review, User
from app.models.models import utcnow
from app.schemas.schemas import ReviewOut
from app.services import audit, experience
from app.services import reviews as review_service

router = APIRouter(prefix="/admin/reviews", tags=["admin-reviews"], dependencies=[Depends(require_permissions("marketing"))])


class ReviewResponse(BaseModel):
    response: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


async def _review(session: AsyncSession, review_id: str) -> Review:
    review = await session.get(Review, review_id, with_for_update=True)
    if review is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="نظر پیدا نشد")
    return review


@router.get("", response_model=list[ReviewOut])
async def admin_list_reviews(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> list[ReviewOut]:
    stmt = select(Review).order_by(Review.created_at.desc(), Review.id).limit(limit).offset(offset)
    if status_filter:
        stmt = stmt.where(Review.status == status_filter)
    rows = list(await session.scalars(stmt))
    photos = await review_service.photo_map(session, rows)
    return [review_service.serialize_review(review, photo_ids=photos.get(review.id)) for review in rows]


@router.post("/{review_id}/approve", response_model=ReviewOut)
async def admin_approve_review(
    review_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("marketing")),
) -> ReviewOut:
    review = await _review(session, review_id)
    review.status = review_service.PUBLISHED
    audit.log(session, admin.id, "review_approve", entity="review", entity_id=review.id)
    await session.commit()
    return review_service.serialize_review(review)


@router.post("/{review_id}/hide", response_model=ReviewOut)
async def admin_hide_review(
    review_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("marketing")),
) -> ReviewOut:
    review = await _review(session, review_id)
    review.status = review_service.HIDDEN
    audit.log(session, admin.id, "review_hide", entity="review", entity_id=review.id)
    await session.commit()
    return review_service.serialize_review(review)


@router.delete("/{review_id}")
async def admin_delete_review(
    review_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("marketing")),
) -> dict:
    review = await _review(session, review_id)
    audit.log(session, admin.id, "review_delete", entity="review", entity_id=review.id)
    await review_service.delete_review(session, review)
    await session.commit()
    return {"ok": True}


@router.put(
    "/{review_id}/response", response_model=ReviewOut, dependencies=[Depends(experience.require_experience)]
)
async def respond_to_review(
    review_id: str,
    payload: ReviewResponse,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("marketing")),
) -> ReviewOut:
    review = await _review(session, review_id)
    review.merchant_response = payload.response or None
    review.merchant_responded_at = utcnow() if payload.response else None
    audit.log(session, admin.id, "review_response_update", entity="review", entity_id=review.id)
    await session.commit()
    photos = await review_service.photo_map(session, [review])
    return review_service.serialize_review(review, photo_ids=photos.get(review.id))
