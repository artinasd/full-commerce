from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.deps import get_optional_user, require_permissions
from app.core.money import MAX_IRR
from app.models import Bundle, Plan, Product, PromoCode, StockAlert, User
from app.schemas.schemas import CheckoutQuote
from app.services import audit, checkout, courses, experience, inventory, promos, sms
from app.services.catalog import public_offer, visible_fulfillments

router = APIRouter(tags=["growth"])


class PromoValidateIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    plan_id: str


class PromoValidateOut(BaseModel):
    quote: CheckoutQuote
    code: str
    kind: str
    value: int
    discount_irr: int
    final_price_irr: int


class PromoIn(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    kind: Literal["percent", "fixed"] = "percent"
    value: int = Field(gt=0, le=MAX_IRR, strict=True)
    max_uses: int | None = Field(default=None, gt=0)
    product_id: str | None = None
    expires_at: datetime | None = None
    is_active: bool = True


class PromoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    code: str
    kind: str
    value: int
    max_uses: int | None
    used_count: int
    product_id: str | None
    expires_at: datetime | None
    is_active: bool
    created_at: datetime


class StockAlertIn(BaseModel):
    plan_id: str | None = None
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=28)


class BundleIn(BaseModel):
    slug: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=160)
    description: str = ""
    plan_ids: list[str] = Field(min_length=2)
    discount_percent: int = Field(ge=1, le=80, default=10)
    is_active: bool = True


class BundleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    slug: str
    name: str
    description: str
    plan_ids: list[str]
    discount_percent: int
    is_active: bool
    created_at: datetime


@router.post("/promos/validate", response_model=PromoValidateOut)
async def validate_promo_code(
    payload: PromoValidateIn,
    session: AsyncSession = Depends(get_session),
) -> PromoValidateOut:
    plan = await session.scalar(select(Plan).join(Product).where(Plan.id == payload.plan_id, Product.is_active))
    if plan is None or not plan.is_active or plan.fulfillment not in visible_fulfillments():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="پلن پیدا نشد")
    try:
        promo, discount, final_price = await promos.validate_promo(session, payload.code, plan)
    except promos.PromoError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    return PromoValidateOut(
        quote=checkout.quote(plan, final_price),
        code=promo.code,
        kind=promo.kind,
        value=promo.value,
        discount_irr=discount,
        final_price_irr=final_price,
    )


@router.get("/admin/promos", response_model=list[PromoOut], dependencies=[Depends(require_permissions("marketing"))])
async def list_promos(session: AsyncSession = Depends(get_session)) -> list[PromoOut]:
    rows = (await session.execute(select(PromoCode).order_by(PromoCode.created_at.desc()))).scalars().all()
    return [PromoOut.model_validate(r) for r in rows]


@router.post(
    "/admin/promos",
    response_model=PromoOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permissions("marketing"))],
)
async def create_promo(
    payload: PromoIn,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("marketing")),
) -> PromoOut:
    code = payload.code.strip().upper()
    existing = await session.scalar(select(PromoCode).where(PromoCode.code == code))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="این کد تخفیف قبلاً ثبت شده است")
    promo = PromoCode(
        code=code,
        kind=payload.kind,
        value=payload.value,
        max_uses=payload.max_uses,
        product_id=payload.product_id,
        expires_at=payload.expires_at,
        is_active=payload.is_active,
    )
    session.add(promo)
    await session.flush()
    audit.log(session, admin.id, "promo_create", entity="promo", entity_id=promo.id, meta={"code": code})
    await session.commit()
    return PromoOut.model_validate(promo)


@router.patch("/admin/promos/{promo_id}", response_model=PromoOut, dependencies=[Depends(require_permissions("marketing"))])
async def update_promo(
    promo_id: str,
    payload: PromoIn,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("marketing")),
) -> PromoOut:
    promo = await session.get(PromoCode, promo_id)
    if promo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="کد تخفیف پیدا نشد")
    promo.code = payload.code.strip().upper()
    promo.kind = payload.kind
    promo.value = payload.value
    promo.max_uses = payload.max_uses
    promo.product_id = payload.product_id
    promo.expires_at = payload.expires_at
    promo.is_active = payload.is_active
    audit.log(session, admin.id, "promo_update", entity="promo", entity_id=promo.id)
    await session.commit()
    return PromoOut.model_validate(promo)


@router.delete("/admin/promos/{promo_id}", dependencies=[Depends(require_permissions("marketing"))])
async def delete_promo(
    promo_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("marketing")),
) -> dict:
    promo = await session.get(PromoCode, promo_id)
    if promo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="کد تخفیف پیدا نشد")
    await session.delete(promo)
    audit.log(session, admin.id, "promo_delete", entity="promo", entity_id=promo_id)
    await session.commit()
    return {"ok": True}


@router.post("/products/{slug}/stock-alert", status_code=status.HTTP_201_CREATED)
async def create_stock_alert(
    slug: str,
    payload: StockAlertIn,
    request: Request,
    user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    from app.core.cache import cache

    ip = request.client.host if request.client else "unknown"
    if await cache.incr(f"stock_alert:ip:{ip}", 300) > 15:
        raise HTTPException(status_code=429, detail="تعداد درخواست‌های اطلاع‌رسانی زیاد است؛ کمی صبر کنید")
    # Serialize duplicate signups and check eligibility while holding the product lock.
    product = await session.scalar(select(Product).where(Product.slug == slug, public_offer()).with_for_update())
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="محصول پیدا نشد")
    email = str(payload.email).lower().strip() if payload.email else (user.email if user else None)
    raw_phone = (payload.phone or "").strip()
    if raw_phone:
        try:
            phone = sms.normalize_iran_phone(raw_phone)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from None
    else:
        phone = user.phone if (user and user.phone_verified and user.phone) else None
    telegram_id = user.telegram_id if user else None
    if not email and not telegram_id and not phone:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="برای ثبت اطلاع‌رسانی، ایمیل یا شماره موبایل خود را وارد کنید یا وارد حساب شوید",
        )
    if payload.plan_id is not None and not await session.scalar(
        select(Plan.id).where(Plan.id == payload.plan_id, Plan.product_id == product.id, Plan.is_active.is_(True), Plan.fulfillment.in_(visible_fulfillments()))
    ):
        raise HTTPException(status_code=400, detail="پلن برای این محصول معتبر نیست")
    if experience.enabled():
        allowed = visible_fulfillments()
        plans = [
            plan for plan in product.plans if plan.is_active and plan.fulfillment in allowed
            and (payload.plan_id is None or plan.id == payload.plan_id)
        ]
        counts = await inventory.available_counts(session, [plan.id for plan in plans])
        course_offers = await courses.offers(session, [plan.id for plan in plans])
        if any(
            (bool(plan.asset_id or plan.id in course_offers) if plan.fulfillment == "download" else counts.get(plan.id, 0))
            for plan in plans
        ):
            raise HTTPException(409, "این محصول در حال حاضر موجود است")
    existing = await session.scalar(select(StockAlert).where(
        StockAlert.product_id == product.id, StockAlert.plan_id == payload.plan_id,
        StockAlert.status == "pending", StockAlert.email == email,
        StockAlert.phone == phone, StockAlert.telegram_id == telegram_id,
    ))
    if existing:
        return {"ok": True, "id": existing.id}
    alert = StockAlert(
        product_id=product.id,
        plan_id=payload.plan_id,
        user_id=user.id if user else None,
        email=email,
        phone=phone,
        telegram_id=telegram_id,
        status="pending",
    )
    session.add(alert)
    await session.commit()
    return {"ok": True, "id": alert.id}


@router.get("/bundles", response_model=list[BundleOut])
async def list_bundles(session: AsyncSession = Depends(get_session)) -> list[BundleOut]:
    rows = (
        await session.execute(select(Bundle).where(Bundle.is_active.is_(True)).order_by(Bundle.created_at.desc()))
    ).scalars().all()
    return [BundleOut.model_validate(r) for r in rows]


@router.post(
    "/admin/bundles",
    response_model=BundleOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permissions("marketing"))],
)
async def create_bundle(
    payload: BundleIn,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("marketing")),
) -> BundleOut:
    existing = await session.scalar(select(Bundle).where(Bundle.slug == payload.slug))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="این اسلاگ قبلاً ثبت شده است")
    bundle = Bundle(**payload.model_dump())
    session.add(bundle)
    await session.flush()
    audit.log(session, admin.id, "bundle_create", entity="bundle", entity_id=bundle.id, meta={"slug": bundle.slug})
    await session.commit()
    return BundleOut.model_validate(bundle)
