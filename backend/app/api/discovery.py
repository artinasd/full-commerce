"""Bounded public catalog reads. Prices use IRR, or cents for the legacy USDT profile."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.models import Plan, Product
from app.schemas.schemas import PlanOut
from app.services.catalog import serialize_products
from app.services.discovery import Filters, Page, Results, Suggestion, discover, slugs, suggestions

router = APIRouter(prefix="/catalog", tags=["catalog"])
Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/search")
async def search(session: Session, filters: Annotated[Filters, Query()]) -> Results:
    """Repeat attr=slug:value or option=axis:value. Values within an axis are alternatives."""
    return await discover(session, filters)


@router.get("/suggest")
async def autocomplete(session: Session, q: Annotated[str, Query(max_length=120)]) -> list[Suggestion]:
    return await suggestions(session, q)


@router.get("/slugs")
async def sitemap(
    session: Session,
    page: int = Query(1, ge=1, le=1_000_000),
    page_size: int = Query(1000, ge=1, le=1000),
) -> Page[str]:
    return await slugs(session, page, page_size)


@router.get("/plans/{plan_id}")
async def by_plan(plan_id: str, session: Session) -> PlanOut:
    product = await session.scalar(select(Product).join(Plan).where(Product.is_active, Plan.id == plan_id))
    if product:
        for item in await serialize_products(session, [product]):
            for plan in item.plans:
                if plan.id == plan_id:
                    return plan
    raise HTTPException(404, "Unknown variant")
