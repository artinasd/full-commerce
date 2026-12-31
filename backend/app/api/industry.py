"""Physical industry catalog, traceable stock and production controls."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.api.admin import _notify_restock
from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import get_current_user, require_permissions
from app.core.money import MAX_IRR
from app.models import InventoryItem, Order, OrderLine, Plan, Product, User, Warehouse
from app.models.industry import DeliveryQuote, IndustryProduct
from app.models.models import utcnow
from app.services import audit, catalog, industry, inventory, locations, orders, shipping, vault
from app.services.preferences import preferences

router = APIRouter(tags=["industry"])
DB = Annotated[AsyncSession, Depends(get_session)]
CatalogStaff = Annotated[User, Depends(require_permissions("catalog"))]
InventoryStaff = Annotated[User, Depends(require_permissions("inventory"))]
OrderStaff = Annotated[User, Depends(require_permissions("orders"))]
Buyer = Annotated[User, Depends(get_current_user)]


def require_physical_industry() -> None:
    if not industry.PHYSICAL_INDUSTRIES.intersection(get_settings().store.commerce.industries):
        raise HTTPException(404, "این ابزار برای فروشگاه فعال نیست")


@router.get("/industry/products/{product_id}", dependencies=[Depends(require_physical_industry)])
async def public_product(product_id: industry.Identifier, session: DB):
    if not await session.scalar(select(Product.id).where(Product.id == product_id, catalog.public_offer())):
        raise HTTPException(404, "کالا پیدا نشد")
    details = (await industry.configurations(session, [product_id])).get(product_id)
    if not details:
        return None
    return {**details.model_dump(), "relationships": await industry.related(session, details)}


@router.get("/admin/industry/products/{product_id}", dependencies=[Depends(require_physical_industry)])
async def staff_product(product_id: industry.Identifier, session: DB, actor: CatalogStaff):
    return (await industry.configurations(session, [product_id])).get(product_id)


@router.put("/admin/industry/products/{product_id}", dependencies=[Depends(require_physical_industry)])
async def write_product(product_id: industry.Identifier, payload: industry.ProductDetails, session: DB, actor: CatalogStaff):
    if not industry.enabled(payload.industry):
        raise HTTPException(404, "فعالیت برای این فروشگاه فعال نیست")
    product = await session.scalar(select(Product.id).where(Product.id == product_id).with_for_update())
    if not product or not await session.scalar(select(Plan.id).where(
        Plan.product_id == product_id, Plan.fulfillment == "physical",
    ).limit(1)):
        raise HTTPException(404, "کالای فیزیکی پیدا نشد")
    await industry.validate_links(session, product_id, payload)
    row = await session.get(IndustryProduct, product_id)
    if row is None:
        row = IndustryProduct(product_id=product_id)
        session.add(row)
    row.industry, row.settings, row.revised_at = payload.industry, payload.model_dump(mode="json"), utcnow()
    audit.log(session, actor.id, "industry_product_update", entity="product", entity_id=product_id,
              meta={"industry": row.industry})
    await session.commit()
    return payload


class TrackedReceipt(industry.Details):
    plan_id: industry.Identifier
    warehouse_id: industry.Identifier = "main"
    quantity: int = Field(default=1, strict=True, ge=1, le=500)
    batch_code: str | None = Field(default=None, min_length=1, max_length=100)
    expires_on: date | None = None
    serials: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(default_factory=list, max_length=500)
    unit_cost_irr: int | None = Field(default=None, strict=True, ge=0, le=MAX_IRR)

    @model_validator(mode="after")
    def checked(self):
        self.serials = [code.strip() for code in self.serials]
        if self.serials and ("" in self.serials or len(set(self.serials)) != len(self.serials) or self.quantity != len(self.serials)):
            raise ValueError("برای هر واحد شماره سریال یکتا وارد کنید")
        if bool(self.batch_code) != bool(self.expires_on) or (self.expires_on and self.expires_on < industry.today()):
            raise ValueError("شماره بچ و تاریخ انقضای معتبر را با هم وارد کنید")
        if not (self.batch_code or self.serials):
            raise ValueError("شماره بچ یا سریال لازم است")
        return self


@router.post("/admin/industry/stock", status_code=201, dependencies=[Depends(require_physical_industry)])
async def track_stock(payload: TrackedReceipt, session: DB, actor: InventoryStaff):
    if (payload.batch_code and not industry.enabled("cosmetics")) or (payload.serials and not industry.enabled("electronics")):
        raise HTTPException(404, "این روش ثبت موجودی فعال نیست")
    plan = await session.get(Plan, payload.plan_id)
    if not plan or plan.fulfillment != "physical":
        raise HTTPException(404, "مدل فیزیکی پیدا نشد")
    if payload.warehouse_id != "main" and not (await preferences(session)).multi_warehouse:
        raise HTTPException(404, "انبار در دسترس نیست")
    if payload.warehouse_id != "main" and not await session.get(Warehouse, payload.warehouse_id, with_for_update=True):
        raise HTTPException(404, "انبار در دسترس نیست")

    def values() -> Iterator[dict]:
        if payload.serials:
            yield from ({"serial_number": code} for code in payload.serials)
        else:
            yield from ({} for _ in range(payload.quantity))

    try:
        added = await inventory.add_items(
            session, plan.id, values(), warehouse_id=payload.warehouse_id, unit_cost_irr=payload.unit_cost_irr,
            actor_id=actor.id, batch_code=payload.batch_code, expires_on=payload.expires_on,
            track_serials=bool(payload.serials),
        )
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "شماره سریال قبلاً ثبت شده است") from None
    await _notify_restock(session, plan, added)
    audit.log(session, actor.id, "industry_stock_receive", entity="plan", entity_id=plan.id, meta={"added": added})
    await session.commit()
    return {"added": added}


@router.get("/admin/industry/stock/{plan_id}", dependencies=[Depends(require_physical_industry)])
async def tracked_stock(plan_id: industry.Identifier, session: DB, actor: InventoryStaff, offset: int = Query(0, ge=0)):
    kinds = []
    if industry.enabled("cosmetics"):
        kinds.append(InventoryItem.batch_code.is_not(None))
    if industry.enabled("electronics"):
        kinds.append(InventoryItem.serial_number.is_not(None))
    if not kinds:
        raise HTTPException(404, "رهگیری موجودی فعال نیست")
    rows = (await session.execute(select(
        InventoryItem.id, InventoryItem.warehouse_id, InventoryItem.status,
        InventoryItem.batch_code, InventoryItem.expires_on, InventoryItem.serial_number,
    ).where(InventoryItem.plan_id == plan_id, or_(*kinds)).order_by(
        InventoryItem.expires_on.asc().nulls_last(), InventoryItem.id,
    ).offset(offset).limit(100))).mappings()
    today = industry.today()
    return [{**row, "expired": bool(row.expires_on and row.expires_on < today)} for row in rows]


@router.get("/orders/{order_id}/industry-details")
async def receipt(order_id: industry.Identifier, session: DB, response: Response,
                  owner: Annotated[User, Depends(shipping.order_user)]):
    response.headers["Cache-Control"] = "private, no-store"
    return await receipt_details(session, order_id, owner.id)


@router.get("/admin/orders/{order_id}/industry-details", dependencies=[Depends(require_physical_industry)])
async def staff_receipt(order_id: industry.Identifier, session: DB, response: Response, actor: OrderStaff):
    response.headers["Cache-Control"] = "private, no-store"
    return await receipt_details(session, order_id)


async def receipt_details(session: AsyncSession, order_id: str, owner_id: str | None = None):
    query = select(OrderLine, Order.paid_at).join(Order).options(undefer(OrderLine.industry_snapshot)).where(
        OrderLine.order_id == order_id, OrderLine.industry_snapshot.is_not(None),
    ).order_by(OrderLine.position)
    lines = await session.execute(query.where(Order.user_id == owner_id) if owner_id else query)
    return {line.id: {key: value for key, value in industry.line_details(line).items()
                      if paid_at or key not in {"batch_code", "expires_on", "serial_number"}} for line, paid_at in lines}


@router.get("/admin/industry/production", dependencies=[Depends(require_physical_industry)])
async def production_queue(session: DB, actor: OrderStaff, offset: int = Query(0, ge=0)):
    if not (industry.enabled("craft") or industry.enabled("furniture")):
        raise HTTPException(404, "تولید سفارشی فعال نیست")
    lines = await session.scalars(select(OrderLine).options(undefer(OrderLine.industry_snapshot)).where(
        OrderLine.status == "processing", OrderLine.production_status.is_not(None),
    ).order_by(OrderLine.order_id, OrderLine.position).offset(offset).limit(60))
    return [dict(line_id=line.id, order_id=line.order_id, product=line.product_name, variant=line.plan_name,
                 **industry.line_details(line)) for line in lines]


class ProductionUpdate(industry.Details):
    status: Literal["producing", "ready"]


@router.put("/admin/industry/production/{order_id}/{line_id}", dependencies=[Depends(require_physical_industry)])
async def advance_production(order_id: industry.Identifier, line_id: industry.Identifier, payload: ProductionUpdate,
                             session: DB, actor: OrderStaff):
    if not (industry.enabled("craft") or industry.enabled("furniture")):
        raise HTTPException(404, "تولید سفارشی فعال نیست")
    order = await orders._lock_order(session, order_id)
    line = next((line for line in order.lines if line.id == line_id), None) if order else None
    before = {"producing": "queued", "ready": "producing"}[payload.status]
    if not line or line.status != "processing" or line.production_status not in {before, payload.status}:
        raise HTTPException(409, "وضعیت ساخت قابل تغییر نیست")
    if line.production_status != payload.status:
        line.production_status = payload.status
        audit.log(session, actor.id, "industry_production", entity="order_line", entity_id=line.id,
                  meta={"status": payload.status})
        await session.commit()
    return {"status": line.production_status}


def require_furniture() -> None:
    if not industry.enabled("furniture"):
        raise HTTPException(404, "استعلام مبلمان فعال نیست")


class DeliveryRequest(industry.Details):
    plan_id: industry.Identifier
    quantity: int = Field(default=1, strict=True, ge=1, le=1000)
    zone: str = Field(min_length=2, max_length=10)
    province: str = Field(min_length=1, max_length=80)
    city: str = Field(min_length=1, max_length=80)
    postal: str = Field(pattern=r"^[0-9]{10}$")
    notes: str = Field(default="", max_length=500)


def quote_view(row: DeliveryQuote, *, include_notes: bool = True) -> dict:
    private = vault.decrypt_item(row.encrypted_location)
    location = private["display"]
    return dict(id=row.id, plan_id=row.plan_id, quantity=row.quantity, zone=row.zone, location=location,
                notes=private["notes"] if include_notes else None, fee_irr=row.fee_irr, method_id=row.method_id,
                order_id=row.order_id, expires_at=row.expires_at, created_at=row.created_at)


@router.get("/account/industry/delivery-quotes", dependencies=[Depends(require_furniture)])
async def delivery_quotes(session: DB, buyer: Buyer, plan: industry.Identifier | None = None):
    policy = await shipping.active_rules(session)
    rows = await session.scalars(select(DeliveryQuote).where(DeliveryQuote.user_id == buyer.id).order_by(
        DeliveryQuote.created_at.desc(), DeliveryQuote.id,
    ).limit(30))
    name = None
    if plan:
        name = (await session.execute(select(Plan.name, Product.name).join(Product).where(
            Plan.id == plan, Product.is_active, Plan.is_active, Plan.fulfillment == "physical",
        ))).first()
    return dict(quotes=[quote_view(row) for row in rows], zones=[dict(id=z.id, label=z.label) for z in policy.zones]
                if policy else [], product=" · ".join(reversed(name)) if name else None)


@router.get("/account/industry/delivery-quotes/{quote_id}", dependencies=[Depends(require_furniture)])
async def read_delivery_quote(quote_id: industry.Identifier, session: DB, buyer: Buyer):
    row = await session.get(DeliveryQuote, quote_id)
    if not row or row.user_id != buyer.id:
        raise HTTPException(404, "استعلام ارسال پیدا نشد")
    return quote_view(row, include_notes=False)


@router.post("/account/industry/delivery-quotes", status_code=201, dependencies=[Depends(require_furniture)])
async def request_delivery_quote(payload: DeliveryRequest, session: DB, buyer: Buyer):
    await session.scalar(select(User.id).where(User.id == buyer.id).with_for_update())
    plan = await session.get(Plan, payload.plan_id)
    if (not plan or plan.fulfillment != "physical" or not plan.is_active
            or not await session.scalar(select(Product.id).where(Product.id == plan.product_id, Product.is_active))):
        raise HTTPException(404, "مدل فیزیکی پیدا نشد")
    settings = (await industry.configurations(session, [plan.product_id])).get(plan.product_id)
    policy = await shipping.active_rules(session)
    if not settings or not settings.delivery_quote or not policy or payload.zone not in {zone.id for zone in policy.zones}:
        raise HTTPException(422, "استعلام برای این مدل یا منطقه در دسترس نیست")
    if payload.quantity > get_settings().store.commerce.max_cart_units:
        raise HTTPException(422, "تعداد کالا بیش از سقف سبد است")
    if payload.zone.startswith("IR"):
        try:
            locations.validate_iran_postal_code(
                payload.postal, allow_po_box=(await preferences(session)).address_rules.allow_po_box_postal,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
    recent = await session.scalar(select(func.count()).select_from(DeliveryQuote).where(
        DeliveryQuote.user_id == buyer.id, DeliveryQuote.created_at >= utcnow() - timedelta(days=1),
    ))
    if recent >= 10:
        raise HTTPException(429, "حداکثر ده استعلام در روز مجاز است")
    location = payload.model_dump(include={"province", "city", "postal"})
    row = DeliveryQuote(user_id=buyer.id, plan_id=plan.id, quantity=payload.quantity, zone=payload.zone,
                        encrypted_location=vault.encrypt_item(dict(display=location, notes=payload.notes,
                                                                location=industry.location_model(**location))))
    session.add(row)
    await session.commit()
    return quote_view(row)


@router.get("/admin/industry/delivery-quotes", dependencies=[Depends(require_furniture)])
async def staff_delivery_quotes(session: DB, actor: OrderStaff, offset: int = Query(0, ge=0)):
    rows = (await session.execute(select(DeliveryQuote, Plan.name, Product.name).join(
        Plan, Plan.id == DeliveryQuote.plan_id,
    ).join(Product).where(DeliveryQuote.order_id.is_(None)).order_by(
        DeliveryQuote.created_at.desc(), DeliveryQuote.id,
    ).offset(offset).limit(60))).all()
    policy = await shipping.active_rules(session)
    methods = [dict(id=m.id, name=m.name) for m in policy.methods if m.active] if policy else []
    if not methods:
        methods = [dict(id="zone-default", name="تحویل منطقه‌ای")]
    return dict(quotes=[{**quote_view(row), "product": product, "variant": plan} for row, plan, product in rows], methods=methods)


class DeliveryRate(industry.Details):
    fee_irr: int = Field(strict=True, ge=0, le=MAX_IRR)
    method_id: str = Field(min_length=1, max_length=48)
    valid_hours: int = Field(default=48, strict=True, ge=1, le=168)


@router.put("/admin/industry/delivery-quotes/{quote_id}", dependencies=[Depends(require_furniture)])
async def approve_delivery_quote(quote_id: industry.Identifier, payload: DeliveryRate, session: DB, actor: OrderStaff):
    row = await session.get(DeliveryQuote, quote_id, with_for_update=True, populate_existing=True)
    if not row or row.order_id:
        raise HTTPException(409, "استعلام قابل تغییر نیست")
    policy = await shipping.active_rules(session)
    methods = {m.id for m in policy.methods if m.active} if policy else set()
    if not policy or payload.method_id not in (methods or {"zone-default"}):
        raise HTTPException(422, "روش ارسال در دسترس نیست")
    if row.created_at.replace(tzinfo=UTC) < datetime.now(UTC) - timedelta(days=30):
        raise HTTPException(409, "برای این ارسال استعلام جدید ثبت کنید")
    row.fee_irr, row.expires_at, row.method_id = payload.fee_irr, utcnow() + timedelta(hours=payload.valid_hours), payload.method_id
    audit.log(session, actor.id, "industry_delivery_rate", entity="delivery_quote", entity_id=row.id,
              meta={"fee_irr": row.fee_irr, "method": row.method_id})
    await session.commit()
    return quote_view(row)
