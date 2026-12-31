from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.schemas.schemas import CompareDetailOut, CompareSummaryOut
from app.services.catalog import editorial_products
from app.services.compare import get_comparison, list_comparisons

router = APIRouter(prefix="/compare", tags=["compare"])


@router.get("", response_model=list[CompareSummaryOut])
async def list_compare(
    session: AsyncSession = Depends(get_session),
    product: str | None = None,
    limit: int = Query(default=60, ge=1, le=100),
) -> list[CompareSummaryOut]:
    rows = await editorial_products(session, [product] if product else [], limit + 1)
    return list_comparisons(rows, slug=product, limit=limit)


@router.get("/{slug}", response_model=CompareDetailOut)
async def get_compare(slug: str, session: AsyncSession = Depends(get_session)) -> CompareDetailOut:
    detail = get_comparison(await editorial_products(session, slug.split("-vs-", 2)), slug)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="صفحه مقایسه پیدا نشد")
    return detail
