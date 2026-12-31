from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import get_current_user, require_permissions
from app.models.experience import ExperienceItem, ProductQuestion, ProductRelationship
from app.models.models import Plan, Product, StockAlert, User, utcnow
from app.schemas.schemas import ProductOut
from app.services import audit, experience

router = APIRouter(tags=["customer-experience"], dependencies=[Depends(experience.require_experience)])
marketing = require_permissions("marketing")
ProductId = Annotated[str, StringConstraints(min_length=1, max_length=36)]


class ProductIds(BaseModel):
    product_ids: list[ProductId] = Field(max_length=experience.WISHLIST_LIMIT)


class QuestionIn(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]


class QuestionOut(BaseModel):
    id: str
    question: str
    answer: str
    status: str
    created_at: datetime


class StaffQuestion(QuestionOut):
    product_name: str
    product_slug: str


class ModerateQuestion(BaseModel):
    status: Literal["published", "hidden"]
    answer: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""


class RelationshipIn(BaseModel):
    related: list[ProductId] = Field(default_factory=list, max_length=6)
    complementary: list[ProductId] = Field(default_factory=list, max_length=6)


class ProductOption(BaseModel):
    id: str
    slug: str
    name: str


class StockAlertOut(BaseModel):
    id: str
    product_name: str
    product_slug: str
    plan_id: str | None
    plan_name: str | None
    status: str
    created_at: datetime
    notified_at: datetime | None


def question_out(row: ProductQuestion) -> QuestionOut:
    return QuestionOut.model_validate(row, from_attributes=True)


@router.post("/experience/products", response_model=list[ProductOut])
async def public_products(payload: ProductIds, session: AsyncSession = Depends(get_session)):
    return await experience.hydrate(session, payload.product_ids)


@router.get("/experience/products/{slug}/recommendations", response_model=dict[str, list[ProductOut]])
async def recommend(slug: str, session: AsyncSession = Depends(get_session)):
    product_id = await experience.product_id_by_slug(session, slug)
    return await experience.recommendations(session, product_id)


@router.get("/experience/wishlist", response_model=list[ProductOut])
async def wishlist(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await experience.wishlist(session, user.id)


@router.post("/experience/wishlist", response_model=list[ProductOut])
async def save_wishlist(
    payload: ProductIds, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    await experience.save_wishlist(session, user.id, payload.product_ids)
    return await experience.wishlist(session, user.id)


@router.get("/experience/wishlist/{product_id}")
async def wishlist_state(
    product_id: ProductId, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> dict[str, bool]:
    return {"saved": await session.get(ExperienceItem, (user.id, product_id)) is not None}


@router.delete("/experience/wishlist/{product_id}", status_code=204)
async def remove_wishlist(
    product_id: ProductId, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    await experience.remove_wishlist(session, user.id, product_id)


@router.get("/experience/products/{slug}/questions", response_model=list[QuestionOut])
async def questions(slug: str, offset: int = Query(0, ge=0), session: AsyncSession = Depends(get_session)):
    product_id = await experience.product_id_by_slug(session, slug)
    rows = await session.scalars(
        select(ProductQuestion).where(
            ProductQuestion.product_id == product_id, ProductQuestion.status == "published"
        ).order_by(ProductQuestion.created_at.desc(), ProductQuestion.id).limit(10).offset(offset)
    )
    return [question_out(row) for row in rows]


@router.post("/experience/products/{slug}/questions", response_model=QuestionOut, status_code=201)
async def ask(
    slug: str, payload: QuestionIn, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    product_id = await experience.product_id_by_slug(session, slug)
    await experience.customer_lock(session, user.id)
    recent = await session.scalar(select(func.count()).select_from(ProductQuestion).where(
        ProductQuestion.user_id == user.id, ProductQuestion.created_at >= utcnow() - timedelta(days=1)
    ))
    if recent >= 10:
        raise HTTPException(429, "حداکثر ۱۰ پرسش در هر روز می‌توانید ثبت کنید")
    row = ProductQuestion(product_id=product_id, user_id=user.id, question=payload.question)
    session.add(row)
    await session.commit()
    return question_out(row)


@router.get("/admin/experience/questions", response_model=list[StaffQuestion], dependencies=[Depends(marketing)])
async def staff_questions(
    status: Literal["pending", "published", "hidden"] = "pending",
    offset: int = Query(0, ge=0), session: AsyncSession = Depends(get_session),
):
    rows = await session.execute(
        select(ProductQuestion, Product.name, Product.slug)
        .join(Product, Product.id == ProductQuestion.product_id).where(ProductQuestion.status == status)
        .order_by(ProductQuestion.created_at.desc(), ProductQuestion.id).limit(20).offset(offset)
    )
    return [
        StaffQuestion(**question_out(row).model_dump(), product_name=name, product_slug=slug)
        for row, name, slug in rows
    ]


@router.put("/admin/experience/questions/{question_id}", response_model=QuestionOut)
async def moderate_question(
    question_id: str, payload: ModerateQuestion, admin: User = Depends(marketing),
    session: AsyncSession = Depends(get_session),
):
    row = await session.get(ProductQuestion, question_id, with_for_update=True)
    if row is None:
        raise HTTPException(404, "پرسش پیدا نشد")
    if payload.status == "published" and not payload.answer:
        raise HTTPException(422, "پاسخ فروشگاه را وارد کنید")
    if payload.answer or payload.status == "published":
        row.answer = payload.answer
    row.status = payload.status
    audit.log(session, admin.id, "product_question_moderate", entity="product_question", entity_id=row.id,
              meta={"status": payload.status})
    await session.commit()
    return question_out(row)


@router.get(
    "/admin/experience/relationships/{product_id}", response_model=RelationshipIn, dependencies=[Depends(marketing)]
)
async def get_relationships(product_id: ProductId, session: AsyncSession = Depends(get_session)):
    if not await session.get(Product, product_id):
        raise HTTPException(404, "محصول پیدا نشد")
    rows = await session.execute(
        select(ProductRelationship.kind, ProductRelationship.related_id)
        .where(ProductRelationship.product_id == product_id).order_by(ProductRelationship.related_id)
    )
    result = RelationshipIn()
    for kind, related in rows:
        getattr(result, kind).append(related)
    return result


@router.put("/admin/experience/relationships/{product_id}", response_model=RelationshipIn)
async def set_relationships(
    product_id: ProductId, payload: RelationshipIn, admin: User = Depends(marketing),
    session: AsyncSession = Depends(get_session),
):
    if not await session.get(Product, product_id, with_for_update=True):
        raise HTTPException(404, "محصول پیدا نشد")
    keys = [*payload.related, *payload.complementary]
    if product_id in keys or len(set(keys)) != len(keys):
        raise HTTPException(422, "هر محصول فقط یک‌بار و برای محصولی دیگر انتخاب می‌شود")
    found = set(await session.scalars(select(Product.id).where(Product.id.in_(keys))))
    if set(keys) != found:
        raise HTTPException(422, "محصول مرتبط نامعتبر است")
    await session.execute(delete(ProductRelationship).where(ProductRelationship.product_id == product_id))
    for kind, ids in payload.model_dump().items():
        session.add_all(ProductRelationship(product_id=product_id, related_id=key, kind=kind) for key in ids)
    audit.log(session, admin.id, "product_relationships_update", entity="product", entity_id=product_id)
    await session.commit()
    return payload


@router.get("/admin/experience/products", response_model=list[ProductOption], dependencies=[Depends(marketing)])
async def staff_product_options(
    q: str = Query("", max_length=120), ids: list[ProductId] = Query(default_factory=list, max_length=12),
    session: AsyncSession = Depends(get_session),
):
    query = select(Product.id, Product.slug, Product.name).order_by(Product.sort_order, Product.name, Product.id)
    if ids:
        query = query.where(Product.id.in_(ids))
    elif q.strip():
        term = q.strip()
        query = query.where(Product.name.icontains(term, autoescape=True) | Product.slug.icontains(term, autoescape=True))
    return [ProductOption(id=key, slug=slug, name=name) for key, slug, name in await session.execute(query.limit(20))]


def stock_alerts_enabled() -> None:
    if "stockAlerts" not in get_settings().store.features:
        raise HTTPException(404, "Not found")


@router.get("/experience/stock-alerts", response_model=list[StockAlertOut], dependencies=[Depends(stock_alerts_enabled)])
async def stock_alerts(
    offset: int = Query(0, ge=0), user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    rows = await session.execute(
        select(StockAlert, Product.name, Product.slug, Plan.name)
        .join(Product, Product.id == StockAlert.product_id).outerjoin(Plan, Plan.id == StockAlert.plan_id)
        .where(StockAlert.user_id == user.id).order_by(StockAlert.created_at.desc(), StockAlert.id).limit(20).offset(offset)
    )
    return [
        StockAlertOut(id=row.id, product_name=product_name, product_slug=slug, plan_id=row.plan_id,
                      plan_name=plan_name, status=row.status, created_at=row.created_at, notified_at=row.notified_at)
        for row, product_name, slug, plan_name in rows
    ]


@router.delete("/experience/stock-alerts/{alert_id}", status_code=204, dependencies=[Depends(stock_alerts_enabled)])
async def cancel_stock_alert(
    alert_id: str, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    await session.execute(update(StockAlert).where(
        StockAlert.id == alert_id, StockAlert.user_id == user.id, StockAlert.status == "pending"
    ).values(status="cancelled"))
    await session.commit()
