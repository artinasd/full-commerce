"""Merchant campaign editor and settlement-based performance reporting."""

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import require_permissions
from app.models import Brand, Category, Order, OrderLine, Plan, Product, User
from app.models.campaigns import PromotionCampaign, PromotionRedemption
from app.services import audit, campaigns, merchant_reports

router = APIRouter(prefix="/admin/promotions", tags=["promotions"])
DB = Annotated[AsyncSession, Depends(get_session)]
Staff = Annotated[User, Depends(require_permissions("marketing"))]
Analyst = Annotated[User, Depends(require_permissions("marketing", "analytics"))]


def _guard() -> None:
    if not campaigns.enabled():
        raise HTTPException(404, "کمپین‌های تخفیف فعال نیستند")


def _view(row: PromotionCampaign) -> dict:
    return {
        "id": row.id, "revision": row.revision, "title": row.title, "code": row.code,
        "enabled": row.enabled, "priority": row.priority, "rules": row.rules,
        "starts_at": row.starts_at.replace(tzinfo=UTC) if row.starts_at else None,
        "ends_at": row.ends_at.replace(tzinfo=UTC) if row.ends_at else None,
    }


@router.get("")
async def listing(
    response: Response, actor: Staff, db: DB, *, page: Annotated[int, Query(ge=1, le=10_000)] = 1,
):
    _guard()
    response.headers["Cache-Control"] = "private, no-store"
    rows = list(await db.scalars(select(PromotionCampaign).order_by(
        PromotionCampaign.created_at.desc(), PromotionCampaign.id,
    ).offset((page - 1) * 40).limit(41)))
    return {"items": [_view(row) for row in rows[:40]], "more": len(rows) > 40}


@router.get("/options")
async def options(
    actor: Staff, db: DB, q: Annotated[str, Query(max_length=100)] = "",
):
    _guard()
    term = "%" + q.strip().replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
    store = get_settings().store.commerce
    result = {}
    for key, model, active in (("products", Product, True), ("categories", Category, store.categories),
                               ("brands", Brand, store.brands)):
        query = select(model.id, model.name).where(or_(model.name.ilike(term, escape="!"), model.id == q))
        if model is Product:
            query = query.where(Product.archived.is_(False))
        rows = await db.execute(query.order_by(model.name, model.id).limit(30)) if active else []
        result[key] = [{"id": pk, "name": name} for pk, name in rows]
    rows = await db.execute(select(Plan.id, Plan.name, Product.name).join(Product).where(
        Product.archived.is_(False), or_(
            Product.name.ilike(term, escape="!"), Plan.name.ilike(term, escape="!"),
            Plan.sku.ilike(term, escape="!"), Plan.id == q,
        ),
    ).order_by(Product.name, Plan.name, Plan.id).limit(40))
    result["variants"] = [{"id": pk, "name": f"{product}: {name}"} for pk, name, product in rows]
    return result


async def _validate_references(db: AsyncSession, rules: campaigns.Rules) -> None:
    cfg = get_settings().store.commerce
    targets = rules.targets
    if (targets.categories and not cfg.categories) or (targets.brands and not cfg.brands):
        raise HTTPException(422, "گروه کالای کمپین در این فروشگاه فعال نیست")
    variants = set(targets.variants)
    if rules.bundle:
        variants.update(rules.bundle.variants)
    if rules.buy_get:
        variants.update(rules.buy_get.reward_variants)
    for model, ids in ((Product, set(targets.products)), (Category, set(targets.categories)),
                       (Brand, set(targets.brands)), (Plan, variants)):
        if ids and set(await db.scalars(select(model.id).where(model.id.in_(ids)))) != ids:
            raise HTTPException(422, "شناسهٔ یکی از کالاها یا گروه‌های کمپین پیدا نشد")


def _fields(payload: campaigns.CampaignInput) -> dict:
    fields = payload.model_dump()
    fields["code"] = payload.code.upper() if payload.code else None
    for key in ("starts_at", "ends_at"):
        if fields[key]:
            fields[key] = fields[key].astimezone(UTC)
    return fields


async def _save(db: AsyncSession, actor: User, row: PromotionCampaign) -> dict:
    try:
        await db.flush()
        audit.log(db, actor.id, "promotion_saved", entity="promotion", entity_id=row.id,
                  meta={"revision": row.revision, "enabled": row.enabled})
        await db.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "این کد تخفیف قبلاً ثبت شده است") from exc
    return _view(row)


@router.post("", status_code=201)
async def create(payload: campaigns.CampaignInput, actor: Staff, db: DB):
    _guard()
    await _validate_references(db, payload.rules)
    row = PromotionCampaign(**_fields(payload))
    db.add(row)
    return await _save(db, actor, row)


@router.put("/{campaign_id}")
async def edit(
    campaign_id: str, payload: campaigns.CampaignInput, actor: Staff, db: DB,
    revision: Annotated[int, Query(ge=1)],
):
    _guard()
    await _validate_references(db, payload.rules)
    try:
        row = await db.scalar(update(PromotionCampaign).where(
            PromotionCampaign.id == campaign_id, PromotionCampaign.revision == revision,
        ).values(**_fields(payload), revision=revision + 1).returning(PromotionCampaign))
    except IntegrityError as exc:
        raise HTTPException(409, "این کد تخفیف قبلاً ثبت شده است") from exc
    if not row:
        raise HTTPException(409, "کمپین تغییر کرده است. اطلاعات را دوباره بارگیری کنید")
    return await _save(db, actor, row)


@router.get("/report")
async def report(
    response: Response, actor: Analyst, db: DB, start: date | None = None, end: date | None = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
):
    _guard()
    response.headers["Cache-Control"] = "private, no-store"
    today = datetime.now(ZoneInfo(get_settings().store.timezone)).date()
    end = end or today
    start = start or end - timedelta(days=29)
    lo, hi, tz = merchant_reports.interval(start, end)
    rows = list(await db.execute(select(PromotionCampaign.id, PromotionCampaign.title, PromotionCampaign.code)
                                 .order_by(PromotionCampaign.created_at.desc(), PromotionCampaign.id)
                                 .offset((page - 1) * 40).limit(41)))
    ids = [row.id for row in rows[:40]]
    red = PromotionRedemption
    line = OrderLine
    stmt = select(red.campaign_id, red.merchandise_irr, red.freight_irr, red.allocations, Order.paid_at,
                  line.position, line.refunded_at).join(Order, Order.id == red.order_id).join(
        line, line.order_id == Order.id,
    ).where(
        red.campaign_id.in_(ids), red.released_at.is_(None), *merchant_reports.PAID,
        or_(and_(line.position == 1, Order.paid_at >= lo, Order.paid_at < hi),
            and_(line.refunded_at >= lo, line.refunded_at < hi)),
    ).execution_options(yield_per=1000)
    totals: dict[str, dict[str, int]] = defaultdict(lambda: dict(
        orders=0, merchandise_irr=0, freight_irr=0, reversed_merchandise_irr=0, reversed_freight_irr=0,
    ))
    async for row in await db.stream(stmt):
        amounts = totals[row.campaign_id]
        if row.position == 1 and start.isoformat() <= merchant_reports.local_day(row.paid_at, tz) <= end.isoformat():
            amounts["orders"] += 1
            amounts["merchandise_irr"] += row.merchandise_irr
            amounts["freight_irr"] += row.freight_irr
        if row.refunded_at and start.isoformat() <= merchant_reports.local_day(row.refunded_at, tz) <= end.isoformat():
            position = str(row.position)
            amounts["reversed_merchandise_irr"] += row.allocations["merchandise"].get(position, 0)
            amounts["reversed_freight_irr"] += row.allocations["freight"].get(position, 0)
    active = await campaigns.usage(db, ids)
    return {
        "start": start, "end": end, "more": len(rows) > 40,
        "items": [dict(id=row.id, title=row.title, code=row.code, quota_used=active.get(row.id, (0, 0))[0],
                       **merchant_reports.transport(totals[row.id])) for row in rows[:40]],
    }
