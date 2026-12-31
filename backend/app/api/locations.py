"""Public Iranian province/city discovery, normalized search, and postal verification APIs."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.config import get_settings
from app.core.db import get_session
from app.services import locations, postal_verification
from app.services.preferences import preferences

router = APIRouter(prefix="/locations", tags=["locations"])
Session = Annotated[AsyncSession, Depends(get_session)]


class PostalVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    postal: str = Field(min_length=5, max_length=24)
    province: str | None = Field(default=None, max_length=80)
    city: str | None = Field(default=None, max_length=80)


@router.get("/iran")
async def iran_locations(response: Response):
    response.headers["Cache-Control"] = "public, max-age=3600"
    return locations.dataset()


@router.get("/iran/provinces")
async def iran_provinces(response: Response):
    response.headers["Cache-Control"] = "public, max-age=3600"
    return locations.list_provinces()


@router.get("/iran/search")
async def search_iran_locations(
    q: str = Query(min_length=1, max_length=60),
    province: str | None = Query(default=None, max_length=80),
    limit: int = Query(default=30, ge=1, le=100),
):
    return {"items": locations.search_locations(q, province=province, limit=limit)}


@router.post("/postal/verify")
async def verify_postal(payload: PostalVerifyIn, request: Request, session: Session):
    if "physical" not in get_settings().store.commerce.fulfillments:
        raise HTTPException(404, "Not found")
    ip = request.client.host if request.client else "unknown"
    if await cache.incr(f"locations:postal:{ip}", 60) > 20:
        raise HTTPException(429, "تعداد درخواست‌ها زیاد است؛ کمی بعد دوباره تلاش کنید")
    prefs = await preferences(session)
    try:
        normalized = locations.validate_iran_postal_code(
            payload.postal, allow_po_box=prefs.address_rules.allow_po_box_postal
        )
    except ValueError as exc:
        return {
            "postal": payload.postal,
            "format_valid": False,
            "verification_status": "mismatch",
            "authoritative": False,
            "message": str(exc),
            "suggested": {},
        }
    adapter = await postal_verification.resolve_adapter(session)
    result = await adapter.verify(
        normalized, expected_province=payload.province, expected_city=payload.city
    )
    return result.to_dict()
