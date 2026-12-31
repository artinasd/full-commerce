"""Merchant warehouse, fulfillment, and settlement workflows."""

import csv
import io
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import permissions_for, require_permissions
from app.core.money import MAX_IRR
from app.core.url_safety import csv_safe
from app.models import (
    AuditLog,
    InventoryItem,
    Order,
    OrderLine,
    OrderNote,
    Payment,
    Plan,
    Product,
    Reconciliation,
    Shipment,
    StockMovement,
    User,
    Warehouse,
)
from app.models.phase3 import CarrierShipment, PaymentRefund
from app.schemas.schemas import OrderLineOut
from app.services import (
    audit,
    campaigns,
    cart,
    checkout,
    grocery,
    industry,
    inventory,
    notifications,
    orders,
    payments,
    referral,
    retention,
    shipping,
    stock,
    vault,
    wallet,
)
from app.services.preferences import preferences

router = APIRouter(prefix="/admin/operations", tags=["operations"])
DB = Annotated[AsyncSession, Depends(get_session)]
InventoryStaff = Annotated[User, Depends(require_permissions("inventory"))]
OrderStaff = Annotated[User, Depends(require_permissions("orders"))]
FinanceStaff = Annotated[User, Depends(require_permissions("orders", "finance"))]
Page = Annotated[int, Query(ge=1, le=500000)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)


class Depot(Input):
    name: str = Field(min_length=2, max_length=100)
    address: str = Field(default="", max_length=300)


@router.post("/warehouses")
async def create_warehouse(payload: Depot, session: DB, actor: InventoryStaff):
    if (
        not (await preferences(session)).multi_warehouse
        or "physical" not in get_settings().store.commerce.fulfillments
    ):
        raise HTTPException(409, "امکان چندانباره فعال نیست")
    if payload.name == "انبار اصلی":
        raise HTTPException(409, "نام انبار تکراری است")
    depot = Warehouse(**payload.model_dump())
    session.add(depot)
    try:
        await session.flush()
        audit.log(session, actor.id, "warehouse_create", entity="warehouse", entity_id=depot.id)
        await session.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "نام انبار تکراری است") from exc
    return {"id": depot.id}


@router.get("/inventory")
async def inventory_rows(
    session: DB,
    actor: InventoryStaff,
    warehouse: str = "main",
    q: str = Query("", max_length=120),
    page: Page = 1,
    low: bool = False,
):
    policy = await preferences(session)
    result = await stock.balance(session, q.strip(), page, warehouse, low, policy.low_stock)
    multi = policy.multi_warehouse and "physical" in get_settings().store.commerce.fulfillments
    depots = [{"id": "main", "name": "انبار اصلی", "address": ""}]
    if multi:
        depots.extend(
            (
                await session.execute(
                    select(Warehouse.id, Warehouse.name, Warehouse.address).order_by(Warehouse.name)
                )
            )
            .mappings()
            .all()
        )
    return {**result, "warehouses": depots, "multi": multi, "default_threshold": policy.low_stock}


@router.get("/movements")
async def history(
    session: DB,
    actor: InventoryStaff,
    plan_id: str = "",
    page: Page = 1,
    warehouse: str = "main",
    discrepancies: bool = False,
):
    await stock.require_depot(session, warehouse)
    stmt = (
        select(StockMovement, Plan.sku, Plan.name, Product.name, User.first_name)
        .join(Plan, Plan.id == StockMovement.plan_id)
        .join(Product, Product.id == Plan.product_id)
        .outerjoin(User, User.id == StockMovement.actor_id)
        .where(
            or_(StockMovement.warehouse_id == warehouse, StockMovement.to_warehouse_id == warehouse),
            Plan.fulfillment.in_(get_settings().store.commerce.fulfillments),
        )
    )
    if plan_id:
        stmt = stmt.where(Plan.id == plan_id)
    if discrepancies:
        stmt = stmt.where(StockMovement.kind == "correct", StockMovement.delta != 0)
    rows = (
        await session.execute(
            stmt.order_by(StockMovement.created_at.desc(), StockMovement.id).offset((page - 1) * 20).limit(21)
        )
    ).all()
    return {
        "items": [
            dict(movement=row, sku=sku or row.plan_id, name=name, product=product, actor=staff)
            for row, sku, name, product, staff in rows[:20]
        ],
        "more": len(rows) > 20,
    }


class Change(Input):
    plan_id: str = Field(min_length=1, max_length=36)
    warehouse_id: str = Field(default="main", min_length=1, max_length=36)
    to_warehouse_id: str | None = Field(None, min_length=1, max_length=36)
    kind: Literal["purchase", "add", "decrease", "correct", "transfer", "damage", "loss", "return"]
    quantity: int = Field(ge=0, le=2_000_000_000)
    expected_available: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=300)
    supplier: str | None = Field(None, min_length=1, max_length=160)
    receipt: str | None = Field(None, min_length=1, max_length=100)
    unit_cost_irr: int | None = Field(None, ge=0, le=MAX_IRR)


@router.post("/adjust")
async def change_inventory(
    payload: Annotated[list[Change], Field(min_length=1, max_length=100)], session: DB, actor: InventoryStaff
):
    if len({(row.plan_id, row.warehouse_id) for row in payload}) != len(payload):
        raise HTTPException(422, "ردیف تکراری است")
    if (
        sum(
            abs(row.quantity - row.expected_available) if row.kind == "correct" else row.quantity
            for row in payload
        )
        > 50000
    ):
        raise HTTPException(422, "مجموع تغییرات بیش از ۵۰ هزار واحد است")
    for row in sorted(payload, key=lambda x: x.plan_id):
        await stock.adjust_stock(session, actor_id=actor.id, **row.model_dump())
    await session.commit()
    return {"count": len(payload)}


class Threshold(Input):
    threshold: int | None = Field(ge=0, le=1000000)


@router.put("/threshold/{plan_id}")
async def update_threshold(plan_id: str, payload: Threshold, session: DB, actor: InventoryStaff):
    plan = await session.get(Plan, plan_id, with_for_update=True)
    if (
        not plan
        or plan.fulfillment not in get_settings().store.commerce.fulfillments
        or plan.fulfillment == "download"
    ):
        raise HTTPException(404, "کالا پیدا نشد")
    plan.low_stock_threshold = payload.threshold
    audit.log(
        session, actor.id, "stock_threshold", entity="plan", entity_id=plan_id, meta=payload.model_dump()
    )
    await session.commit()
    return payload


class Filters(BaseModel):
    page: int = Field(1, ge=1, le=500000)
    q: str = Field("", max_length=255)
    status: str = Field("", max_length=24)
    method: str = Field("", max_length=20)
    line_status: str = Field("", max_length=24)
    guest: bool = False
    start: date | None = None
    end: date | None = None

    def conditions(self, financial: bool):
        result = []
        if term := self.q.strip():
            terms = [
                Order.id.startswith(term, autoescape=True),
                Order.user_id == term,
                User.email == term.lower(),
                User.phone == term,
                Order.lines.any(
                    or_(
                        OrderLine.tracking == term,
                        OrderLine.sku == term,
                        OrderLine.barcode == term,
                        OrderLine.product_name.icontains(term, autoescape=True),
                    )
                ),
            ]
            if financial:
                terms.append(Order.payments.any(or_(Payment.id == term, Payment.settlement_id == term)))
            result.append(or_(*terms))
        if self.status:
            result.append(Order.status == self.status)
        if self.method:
            result.append(Order.payment_method == self.method)
        if self.line_status:
            result.append(Order.lines.any(OrderLine.status == self.line_status))
        if self.guest:
            result.append(Order.shipment.has(Shipment.guest_digest.is_not(None)))
        tz = ZoneInfo(get_settings().store.timezone)
        for day in (self.start, self.end):
            if day and not 1900 <= day.year <= 9900:
                raise HTTPException(422, "تاریخ نامعتبر است")
        if self.start:
            result.append(
                Order.created_at >= datetime.combine(self.start, datetime.min.time(), tz).astimezone(UTC)
            )
        if self.end:
            result.append(
                Order.created_at
                < datetime.combine(self.end + timedelta(days=1), datetime.min.time(), tz).astimezone(UTC)
            )
        return result


@router.get("/orders")
async def order_list(
    session: DB, actor: OrderStaff, filters: Annotated[Filters, Query()], response: Response
):
    response.headers["Cache-Control"] = "private, no-store"
    stmt = (
        select(Order, User)
        .join(User, Order.user_id == User.id)
        .where(*filters.conditions("finance" in permissions_for(actor)))
        .order_by(Order.created_at.desc(), Order.id)
    )
    rows = (await session.execute(stmt.offset((filters.page - 1) * 20).limit(21))).all()
    items = []
    for order, customer in rows[:20]:
        address = shipping.public_details(order.shipment)
        items.append(
            dict(
                id=order.id,
                customer=(
                    address["address"]["name"]
                    if address
                    else customer.first_name or customer.email or customer.phone or customer.id
                ),
                shipment=address,
                product_name=order.product_label,
                plan_name=order.plan_label,
                created_at=order.created_at,
                paid_at=order.paid_at,
                status=order.status,
                is_cart=order.is_cart,
                payment_method=order.payment_method,
                amount_irr=order.amount_irr,
                amount_usdt=str(order.amount_usdt),
                currency=order.currency,
                lines=[OrderLineOut.model_validate(line) for line in order.lines],
            )
        )
    return {
        "items": items,
        "more": len(rows) > 20,
        "can_create": checkout.rial_enabled() and "customers" in permissions_for(actor),
    }


def safe_cell(value):
    return csv_safe(value)


@router.get("/export")
async def export_orders(
    session: DB,
    filters: Annotated[Filters, Query()],
    actor: User = Depends(require_permissions("orders", "exports")),
):
    stmt = (
        select(
            Order.id,
            Order.created_at,
            Order.status,
            Order.payment_method,
            Order.currency,
            OrderLine.id,
            OrderLine.sku,
            OrderLine.product_name,
            OrderLine.plan_name,
            OrderLine.status,
            OrderLine.amount,
            OrderLine.freight,
            OrderLine.tax,
            OrderLine.refunded_at,
        )
        .join(User, Order.user_id == User.id)
        .join(OrderLine, OrderLine.order_id == Order.id)
        .where(*filters.conditions("finance" in permissions_for(actor)))
        .order_by(Order.created_at.desc(), Order.id, OrderLine.position)
    )
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        [
            "سفارش",
            "زمان UTC",
            "وضعیت سفارش",
            "پرداخت",
            "ارز",
            "ردیف",
            "کد کالا",
            "کالا",
            "مدل",
            "وضعیت ردیف",
            "مبلغ ردیف به واحد پایه",
            "ارسال",
            "مالیات",
            "زمان بازپرداخت UTC",
        ]
    )
    count = 0
    async for row in await session.stream(stmt.limit(50001)):
        count += 1
        if count > 50000:
            raise HTTPException(413, "بازه را به حداکثر ۵۰ هزار ردیف محدود کنید")
        writer.writerow([safe_cell(v) if isinstance(v, str) else v for v in row])
    audit.log(session, actor.id, "order_export", entity="order", meta={"rows": count})
    await session.commit()
    return Response(
        out.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="orders.csv"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/orders/{order_id}")
async def order_detail(order_id: str, session: DB, actor: OrderStaff, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    order = await session.get(Order, order_id)
    if not order:
        raise HTTPException(404, "سفارش پیدا نشد")
    user = await session.get(User, order.user_id)
    line_ids = [line.id for line in order.lines]
    events = [dict(at=order.created_at, action="created", info="")]
    for action, at in [
        ("cancelled", order.cancelled_at),
        ("paid", order.paid_at),
        ("delivered", order.delivered_at),
    ]:
        if at:
            events.append(dict(action=action, at=at, info=""))
    for entry in await session.scalars(
        select(AuditLog).where(
            or_(
                (AuditLog.entity == "order") & (AuditLog.entity_id == order_id),
                (AuditLog.entity == "order_line") & AuditLog.entity_id.in_(line_ids),
            )
        )
    ):
        events.append(dict(at=entry.created_at, action=entry.action, info=entry.entity_id[:8]))
    notes = (
        await session.execute(
            select(OrderNote, User.first_name)
            .join(User, User.id == OrderNote.actor_id)
            .where(OrderNote.order_id == order_id)
            .order_by(OrderNote.created_at.desc())
        )
    ).all()
    financial = "finance" in permissions_for(actor)
    payments = (
        [
            dict(
                id=p.id,
                gateway=p.gateway,
                status=p.status,
                amount=p.amount,
                currency=p.currency,
                created_at=p.created_at,
                verified_at=p.verified_at,
                reference=p.settlement_id,
            )
            for p in order.payments
        ]
        if financial
        else []
    )
    picking = dict(
        (
            await session.execute(
                select(InventoryItem.id, Warehouse.name)
                .outerjoin(Warehouse, Warehouse.id == InventoryItem.warehouse_id)
                .where(InventoryItem.order_id == order_id)
            )
        ).all()
    )
    can_customers = "customers" in permissions_for(actor)
    return dict(
        customer=dict(
            id=user.id,
            email=user.email if can_customers else None,
            phone=user.phone if can_customers else None,
            name=user.first_name,
        ),
        customer_note=(vault.decrypt_item(order.encrypted_customer_note)["note"] if order.encrypted_customer_note else None),
        payments=payments,
        events=sorted(events, key=lambda e: orders._as_utc(e["at"]), reverse=True),
        notes=[dict(at=n.created_at, body=n.body, staff=name or n.actor_id[:8]) for n, name in notes],
        warehouses={
            line.id: picking[line.inventory_item_id] or "انبار اصلی"
            for line in order.lines
            if line.inventory_item_id in picking and line.fulfillment == "physical"
        },
        refunds={line.id: line.refund_reference for line in order.lines if line.refunded_at and financial},
    )


class Note(Input):
    body: str = Field(min_length=2, max_length=1200)


@router.post("/orders/{order_id}/{action}")
async def annotate(
    order_id: str, action: Literal["cancel", "note"], payload: Note, session: DB, actor: OrderStaff
):
    order = await orders._lock_order(session, order_id)
    if not order:
        raise HTTPException(404, "سفارش پیدا نشد")
    if action == "cancel":
        is_unshipped_cod = (
            order.payment_method == "cod"
            and not order.paid_at
            and all(line.status == "processing" for line in order.lines)
        )
        if is_unshipped_cod:
            now = datetime.now(UTC)
            await campaigns.release(session, order.id)
            await grocery.release_order(session, order)
            for unit in (await cart.allocations(session, order)).values():
                if unit.status in {"reserved", "sold"}:
                    await inventory.release_item(session, unit)
            for line in order.lines:
                line.status = "cancelled"
            for pay in order.payments:
                if pay.status == "cod_pending":
                    pay.status = "cancelled"
            order.status = "cancelled"
            order.cancelled_at = now
        elif order.status != "pending_payment" or order.paid_at or any(p.verified_at for p in order.payments):
            raise HTTPException(409, "تنها سفارش پرداخت‌نشده قابل لغو است")
        else:
            await orders._close_pending(session, order, "cancelled")
    session.add(OrderNote(order_id=order_id, actor_id=actor.id, body=payload.body))
    audit.log(session, actor.id, "order_" + action, entity="order", entity_id=order_id)
    await session.commit()
    return {"status": order.status}


class Manual(cart.Purchase):
    email: EmailStr
    payment_method: Literal["rial"]


@router.post("/manual")
async def create_order(
    payload: Manual,
    session: DB,
    idempotency_key: str = Header(min_length=8, max_length=128),
    actor: User = Depends(require_permissions("orders", "customers")),
):
    buyer = await session.scalar(
        select(User).where(User.email == str(payload.email).lower(), User.is_active.is_(True))
    )
    if not buyer:
        raise HTTPException(404, "حساب فعال مشتری پیدا نشد")
    payment_id, prior = await checkout.claim(session, buyer.id, "staff:" + actor.id, payload, idempotency_key)
    if prior:
        return {"id": prior.order_id}
    order, payment = await cart.reserve(session, buyer, payload, payment_id)
    audit.log(session, actor.id, "order_manual", entity="order", entity_id=order.id)
    if order.shipment:
        shipping.notify(session, order, "pending")
    await session.commit()
    return {"id": order.id}


@router.get("/offers")
async def offers(session: DB, actor: OrderStaff, q: str = Query(min_length=1, max_length=120)):
    rows = await session.execute(
        select(Plan.id, Plan.sku, Plan.name, Product.name.label("product"), Plan.fulfillment)
        .join(Product)
        .where(
            Plan.is_active,
            Product.is_active,
            Plan.fulfillment.in_(get_settings().store.commerce.fulfillments),
            or_(
                Plan.id == q,
                Plan.sku == q,
                Plan.barcode == q,
                Product.name.icontains(q, autoescape=True),
                Plan.name.icontains(q, autoescape=True),
            ),
        )
        .order_by(Product.name, Plan.name)
        .limit(30)
    )
    return rows.mappings().all()


class Parcel(Input):
    order_id: str = Field(min_length=1, max_length=36)
    lines: list[str] = Field(min_length=1, max_length=1000)
    carrier: str | None = Field(default=None, min_length=1, max_length=80)
    tracking: str | None = Field(default=None, min_length=1, max_length=100)


class Dispatch(Input):
    action: Literal["ship", "deliver"]
    parcels: list[Parcel] = Field(min_length=1, max_length=100)


@router.post("/dispatch")
async def dispatch(payload: Dispatch, session: DB, actor: OrderStaff):
    now = datetime.now(UTC)
    seen = set()
    if sum(len(parcel.lines) for parcel in payload.parcels) > 1000:
        raise HTTPException(422, "حداکثر هزار واحد را انتخاب کنید")
    for parcel in sorted(payload.parcels, key=lambda p: p.order_id):
        if parcel.order_id in seen:
            raise HTTPException(422, "هر سفارش را یک بار انتخاب کنید")
        seen.add(parcel.order_id)
        order = await orders._lock_order(session, parcel.order_id)
        if order and grocery.enabled() and await grocery.for_order(session, order.id):
            raise HTTPException(409, "بسته‌بندی و ارسال را در بخش خواربار ثبت کنید")
        is_cod_open = order and order.payment_method == "cod" and any(p.status == "cod_pending" for p in order.payments)
        if (
            not order
            or not order.shipment
            or (not order.paid_at and not is_cod_open)
            or (not is_cod_open and not any(p.status == "paid" for p in order.payments))
        ):
            raise HTTPException(409, "مرسوله پرداخت‌شده پیدا نشد")
        selected = [
            line for line in order.lines if line.id in parcel.lines and line.fulfillment == "physical"
        ]
        if len(selected) != len(parcel.lines):
            raise HTTPException(422, "ردیف نامعتبر یا تکراری است")
        events = set()
        for line in selected:
            if payload.action == "ship" and line.status == "processing":
                await industry.require_dispatchable(session, line)
                if not parcel.carrier or not parcel.tracking:
                    raise HTTPException(422, "شرکت حمل و رهگیری لازم است")
                line.status, line.shipped_at, line.carrier, line.tracking = (
                    "shipped",
                    now,
                    parcel.carrier,
                    parcel.tracking,
                )
            elif payload.action == "deliver" and line.status == "shipped":
                line.status, line.delivered_at = "delivered", now
            elif payload.action == "deliver" and line.status == "replacement_shipped":
                line.status = "replaced"
                line.replacement = {**line.replacement, "delivered_at": now.isoformat()}
            else:
                raise HTTPException(409, "وضعیت مرسوله تغییر کرده است. فهرست را بازخوانی کنید")
            events.add(line.status)
            audit.log(session, actor.id, "shipping_" + line.status, entity="order_line", entity_id=line.id)
        shipping.summarize(order, now)
        for event in events:
            shipping.notify(session, order, event)
    await session.commit()
    return {"orders": len(seen)}


class Exchange(Input):
    plan_id: str = Field(min_length=1, max_length=36)
    carrier: str = Field(min_length=1, max_length=80)
    tracking: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=2, max_length=300)


@router.post("/exchange/{order_id}/{line_id}")
async def replace(order_id: str, line_id: str, payload: Exchange, session: DB, actor: FinanceStaff):
    order = await orders._lock_order(session, order_id)
    line = next((x for x in order.lines if x.id == line_id), None) if order else None
    if (
        not line
        or line.fulfillment != "physical"
        or line.status != "returned"
        or line.replacement
        or line.refunded_at
        or not order.paid_at
        or not order.shipment
    ):
        raise HTTPException(409, "ابتدا دریافت مرجوعی را تأیید کنید")
    plan = await session.scalar(
        select(Plan)
        .join(Product)
        .where(Plan.id == payload.plan_id, Plan.is_active, Product.is_active, Plan.fulfillment == "physical")
        .with_for_update()
    )
    if not plan or "physical" not in get_settings().store.commerce.fulfillments:
        raise HTTPException(404, "کالای جایگزین فعال نیست")
    if plan.id != line.plan_id and (
        line.currency != "IRR" or plan.price_irr != line.amount - line.tax - line.freight - (line.cod_fee or 0)
    ):
        raise HTTPException(409, "فقط جایگزین همان مدل یا تعویض با کالای هم‌قیمت مجاز است")
    unit = await session.scalar(
        select(InventoryItem)
        .where(
            InventoryItem.plan_id == plan.id,
            inventory.sellable_stock(),
            InventoryItem.id != line.inventory_item_id,
        )
        .order_by(InventoryItem.expires_on.asc().nulls_last(), InventoryItem.created_at, InventoryItem.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if not unit:
        raise HTTPException(409, "واحد جدید برای تعویض موجود نیست")
    now = datetime.now(UTC)
    unit.order_id, unit.status, unit.sold_at = order.id, "sold", now
    line.replacement_item_id = unit.id
    line.replacement_cost_irr = unit.unit_cost_irr if unit.unit_cost_irr is not None else plan.cost_irr
    await session.refresh(line, ["industry_snapshot"])
    existing_snap = vault.decrypt_item(line.industry_snapshot) if line.industry_snapshot else {}
    industry.apply_snapshot(line, existing_snap, unit)
    line.replacement = {
        "sku": plan.sku or plan.id,
        "name": plan.name,
        "product": await session.scalar(select(Product.name).where(Product.id == plan.product_id)),
        "carrier": payload.carrier,
        "tracking": payload.tracking,
        "shipped_at": now.isoformat(),
    }
    line.status = "replacement_shipped"
    session.add(OrderNote(order_id=order_id, actor_id=actor.id, body=payload.reason))
    shipping.summarize(order, now)
    shipping.notify(session, order, line.status)
    audit.log(
        session,
        actor.id,
        "shipping_" + line.status,
        entity="order_line",
        entity_id=line_id,
        meta={"plan_id": plan.id},
    )
    await session.commit()
    return {"status": line.status}


@router.get("/payments")
async def transactions(
    session: DB,
    actor: FinanceStaff,
    mode: Literal["review", "open", "closed"] = "review",
    page: Page = 1,
    q: str = Query("", max_length=160),
):
    p = Payment
    stmt = (
        select(
            p.id,
            p.order_id,
            p.gateway,
            p.kind,
            p.status,
            p.amount,
            p.currency,
            p.verified_at,
            p.settlement_id,
            Order.status.label("order_status"),
            Reconciliation.outcome,
            Reconciliation.evidence,
        )
        .outerjoin(Order, Order.id == p.order_id)
        .outerjoin(Reconciliation, Reconciliation.payment_id == p.id)
        .where(p.status.in_(("payment_review", "paid")))
    )
    if mode == "review":
        stmt = stmt.where(or_(p.status == "payment_review", Order.status == "payment_review"))
    stmt = stmt.where(
        Reconciliation.payment_id.is_not(None) if mode == "closed" else Reconciliation.payment_id.is_(None)
    )
    if q:
        stmt = stmt.where(or_(p.id == q, p.order_id == q, p.settlement_id == q))
    rows = (
        (await session.execute(stmt.order_by(p.verified_at.desc(), p.id).offset(20 * (page - 1)).limit(21)))
        .mappings()
        .all()
    )
    return {"items": rows[:20], "more": len(rows) > 20}


class Decision(Input):
    outcome: Literal["matched", "external_refund", "resolved"]
    evidence: str = Field(min_length=5, max_length=300)


@router.post("/payments/{payment_id}")
async def reconcile(payment_id: str, payload: Decision, session: DB, actor: FinanceStaff):
    payment = await session.get(Payment, payment_id, with_for_update=True)
    if not payment or payment.status not in {"paid", "payment_review"}:
        raise HTTPException(409, "پرداخت تأییدشده پیدا نشد")
    status = (
        await session.scalar(select(Order.status).where(Order.id == payment.order_id))
        if payment.order_id
        else None
    )
    review = payment.status == "payment_review" or status == "payment_review"
    if review == (payload.outcome == "matched"):
        raise HTTPException(422, "نتیجه با وضعیت تراکنش سازگار نیست")
    session.add(Reconciliation(payment_id=payment.id, actor_id=actor.id, **payload.model_dump()))
    audit.log(
        session,
        actor.id,
        "payment_reconcile",
        entity="payment",
        entity_id=payment.id,
        meta={"outcome": payload.outcome},
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "این تراکنش قبلاً بررسی شده است") from exc
    return {"id": payment.id}


class CodActionIn(Input):
    action: Literal["collect_and_deliver", "fail_delivery"]
    reference: str | None = Field(default=None, min_length=3, max_length=120)
    collection_method: Literal["pos", "cash", "carrier"] = "pos"
    reason: str = Field(default="", max_length=300)
    restock: bool = True


@router.post("/cod/{order_id}")
async def handle_cod(order_id: str, payload: CodActionIn, session: DB, actor: OrderStaff):
    """Collect payment & confirm delivery, or record failed COD delivery with restock & abuse tracking."""
    order = await orders._lock_order(session, order_id)
    if not order or order.payment_method != "cod":
        raise HTTPException(404, "سفارش پرداخت در محل پیدا نشد")
    pay = next((p for p in order.payments if p.gateway == "cod"), None)
    if not pay or pay.status != "cod_pending":
        raise HTTPException(409, "این سفارش در وضعیت انتظار تسویه در محل نیست")
    now = datetime.now(UTC)
    buyer = await session.get(User, order.user_id, with_for_update=True)
    if payload.action == "collect_and_deliver":
        if "finance" not in permissions_for(actor):
            raise HTTPException(403, "ثبت وصول وجه نیازمند دسترسی مالی است")
        if not payload.reference:
            raise HTTPException(422, "شماره مرجع رسید پوز یا تسویه حامل الزامی است")
        grocery_request = await grocery.for_order(session, order.id, lock=True)
        if grocery_request and grocery.enabled():
            if grocery_request.state != "shipped" or not await grocery.hold_valid(
                session, grocery_request, grocery.today(), lock=True,
            ):
                raise HTTPException(409, "بسته‌بندی و تحویل معتبر خواربار هنوز ثبت نشده است")
            await grocery.transition(session, grocery_request, grocery_request.revision, state="delivered")
        pay.status = "paid"
        pay.verified_at = now
        pay.settlement_id = f"cod:{payload.reference}"
        pay.payload = {**(pay.payload or {}), "collection_method": payload.collection_method}
        order.paid_at = now
        for line in order.lines:
            if line.fulfillment == "physical" and line.status in {"processing", "shipped"}:
                line.status = "delivered"
                line.delivered_at = now
        shipping.summarize(order, now)
        await referral.reward_referrer(session, order)
        await retention.on_order_settled(session, order, now)
        for cs in await session.scalars(
            select(CarrierShipment).where(
                CarrierShipment.order_id == order.id,
                CarrierShipment.direction == "outbound",
                CarrierShipment.status.notin_(("cancelled", "returned_to_sender")),
            )
        ):
            cs.cod_collected_at = now
            cs.cod_collection_ref = payload.reference
            if cs.status != "delivered":
                cs.status = "delivered"
                cs.delivered_at = now
        notifications.enqueue(
            session,
            "order_paid",
            {
                "order_id": order.id,
                "product_name": order.product_label,
                "plan_name": order.plan_label,
                "amount_irr": order.amount_irr,
            },
            user_id=buyer.id if (buyer and buyer.is_active) else None,
            email=buyer.email if buyer else None,
            phone=buyer.phone if buyer else None,
            dedupe_key=f"cod_paid:{order.id}",
        )
        if order.shipment:
            shipping.notify(session, order, "delivered")
        audit.log(
            session,
            actor.id,
            "cod_collected",
            entity="order",
            entity_id=order.id,
            meta={"reference": payload.reference, "method": payload.collection_method, "amount": pay.amount},
        )
    else:
        if not payload.reason or len(payload.reason) < 3:
            raise HTTPException(422, "علت عدم تحویل را وارد کنید")
        pay.status = "failed"
        pay.payload = {**(pay.payload or {}), "cod_failed": True, "reason": payload.reason}
        await campaigns.release(session, order.id)
        await grocery.release_order(session, order, restock=payload.restock)
        for unit in (await cart.allocations(session, order)).values():
            if unit.status in {"reserved", "sold"}:
                if payload.restock:
                    await inventory.release_item(session, unit)
                else:
                    unit.status = "disabled"
        for line in order.lines:
            if line.fulfillment == "physical":
                line.status = "cancelled"
                line.restocked = payload.restock
        order.status = "cancelled"
        order.cancelled_at = now
        if buyer and buyer.is_active:
            buyer.failed_cod_count = (buyer.failed_cod_count or 0) + 1
        notifications.enqueue(
            session,
            "delivery_failed",
            {"order_id": order.id, "reason": payload.reason},
            user_id=buyer.id if (buyer and buyer.is_active) else None,
            email=buyer.email if buyer else None,
            phone=buyer.phone if buyer else None,
            dedupe_key=f"cod_failed:{order.id}",
        )
        audit.log(
            session,
            actor.id,
            "cod_delivery_failed",
            entity="order",
            entity_id=order.id,
            meta={"reason": payload.reason, "restock": payload.restock},
        )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "شماره مرجع تسویه قبلاً ثبت شده است") from exc
    return {"status": order.status, "payment_status": pay.status}


class ResolveReviewIn(Input):
    action: Literal["fulfill", "credit_wallet", "reverse_gateway", "external_refund"]
    evidence: str = Field(min_length=5, max_length=300)
    reference: str | None = Field(default=None, min_length=3, max_length=125)
    reason: str = Field(default="بررسی پرداخت معلق", min_length=3, max_length=250)


@router.post("/payments/{payment_id}/resolve")
async def resolve_payment_review(
    payment_id: str, payload: ResolveReviewIn, session: DB, actor: FinanceStaff
):
    """Actionable resolution for payment_review orders (fulfill, wallet credit, Zarinpal reverse, bank refund)."""
    payment = await session.get(Payment, payment_id, with_for_update=True)
    if not payment or payment.status not in {"paid", "payment_review"}:
        raise HTTPException(409, "تراکنش نیازمند بررسی پیدا نشد")
    existing_rec = await session.get(Reconciliation, payment.id)
    if existing_rec:
        raise HTTPException(409, "این تراکنش قبلاً تعیین تکلیف شده است")
    order = await orders._lock_order(session, payment.order_id) if payment.order_id else None
    is_review = payment.status == "payment_review" or (order and order.status == "payment_review")
    if not is_review:
        raise HTTPException(422, "این تراکنش در وضعیت payment_review نیست")
    now = datetime.now(UTC)
    outcome = "resolved"
    buyer = await session.get(User, payment.user_id, with_for_update=True) if payment.user_id else None

    if payload.action == "fulfill":
        if not order or not order.is_cart:
            raise HTTPException(422, "تحویل مجدد فقط برای سفارش‌های سبد خرید پشتیبانی می‌شود")
        if await grocery.for_order(session, order.id):
            raise HTTPException(409, "برای سفارش خواربار فاقد رزرو معتبر، بازپرداخت ثبت کنید")
        await campaigns.recover(session, order)
        # Allocate fresh available units for non-download lines
        for line in order.lines:
            if line.fulfillment == "download":
                if not (line.asset_id or line.course_id):
                    raise HTTPException(409, f"فایل دانلودی برای «{line.plan_name or line.sku}» تنظیم نشده است")
                line.status, line.delivered_at = "delivered", now
                if line.duration_days:
                    line.expires_at = now + timedelta(days=line.duration_days)
                continue
            units = await inventory.reserve_items(session, line.plan_id, order.id, 1, now + timedelta(minutes=5))
            if not units:
                raise HTTPException(409, f"موجودی برای «{line.plan_name or line.sku}» کافی نیست")
            unit = units[0]
            unit.status, unit.sold_at, unit.reserved_until = "sold", now, None
            line.inventory_item_id = unit.id
            if line.fulfillment == "physical":
                await session.refresh(line, ["industry_snapshot"])
                snapshot = vault.decrypt_item(line.industry_snapshot) if line.industry_snapshot else None
                industry.apply_snapshot(line, snapshot, unit)
                line.status = "processing"
            else:
                line.status, line.delivered_at = "delivered", now
                if line.duration_days:
                    line.expires_at = now + timedelta(days=line.duration_days)
                    unit.warranty_until = line.expires_at
        shipping.summarize(order, now)
        await referral.reward_referrer(session, order)
        await retention.on_order_settled(session, order, now)
        if order.shipment:
            shipping.notify(session, order, "paid")
        notifications.enqueue(
            session,
            "order_paid",
            {"order_id": order.id, "product_name": order.product_label, "amount_irr": order.amount_irr},
            user_id=buyer.id if (buyer and buyer.is_active) else None,
            email=buyer.email if buyer else None,
            phone=buyer.phone if buyer else None,
            dedupe_key=f"review_fulfill:{payment.id}",
        )
    elif payload.action == "credit_wallet":
        if payment.currency != "IRR" or not buyer or not buyer.is_active:
            raise HTTPException(422, "شارژ کیف پول فقط برای کاربران ثبت‌نام‌شده ریالی مجاز است")
        if buyer.wallet_balance + payment.amount > MAX_IRR:
            raise HTTPException(409, "سقف کیف پول کاربر تکمیل است")
        ref = f"review-wallet:{payment.id}"
        await wallet.credit(
            session, buyer, payment.amount, kind="refund", reference=payment.id, description=payload.reason
        )
        session.add(
            PaymentRefund(
                order_id=order.id if order else None,
                payment_id=payment.id,
                actor_id=actor.id,
                method="wallet",
                amount_irr=payment.amount,
                merchandise_irr=payment.amount,
                reference=ref,
                reason=payload.reason,
                evidence=payload.evidence,
                created_at=now,
            )
        )
        if order:
            order.status = "refunded"
            for line in order.lines:
                line.status = "refunded"
                line.refunded_at = now
                line.refunded_amount = line.amount
                line.refund_reference = f"{ref}:{line.position}"
        notifications.enqueue(
            session,
            "refund_issued",
            {"order_id": order.id if order else "", "amount_irr": payment.amount, "reason": payload.reason},
            user_id=buyer.id,
            email=buyer.email,
            phone=buyer.phone,
            dedupe_key=f"review_refund:{payment.id}",
        )
    elif payload.action == "reverse_gateway":
        outcome = "external_refund"
        try:
            await payments.reverse_zarinpal(payment)
        except payments.PaymentError as exc:
            raise HTTPException(409, str(exc)) from exc
        ref = f"zarinpal-reverse:{payment.authority or payment.id}"
        session.add(
            PaymentRefund(
                order_id=order.id if order else None,
                payment_id=payment.id,
                actor_id=actor.id,
                method="zarinpal_reverse",
                amount_irr=payment.amount,
                merchandise_irr=payment.amount,
                reference=ref,
                reason=payload.reason,
                evidence=payload.evidence,
                created_at=now,
            )
        )
        if order:
            order.status = "refunded"
            for line in order.lines:
                line.status = "refunded"
                line.refunded_at = now
                line.refunded_amount = line.amount
                line.refund_reference = f"{ref}:{line.position}"
    else:
        if payment.currency != "IRR":
            raise HTTPException(422, "ثبت بازپرداخت ریالی فقط برای پرداخت‌های IRR مجاز است")
        outcome = "external_refund"
        if not payload.reference:
            raise HTTPException(422, "شماره مرجع استرداد بانکی الزامی است")
        ref = f"manual-bank:{payload.reference}"
        session.add(
            PaymentRefund(
                order_id=order.id if order else None,
                payment_id=payment.id,
                actor_id=actor.id,
                method="manual_bank",
                amount_irr=payment.amount,
                merchandise_irr=payment.amount,
                reference=ref,
                reason=payload.reason,
                evidence=payload.evidence,
                created_at=now,
            )
        )
        if order:
            order.status = "refunded"
            for line in order.lines:
                line.status = "refunded"
                line.refunded_at = now
                line.refunded_amount = line.amount
                line.refund_reference = f"{ref}:{line.position}"

    if order and payload.action != "fulfill":
        await campaigns.release(session, order.id)
    session.add(
        Reconciliation(payment_id=payment.id, actor_id=actor.id, outcome=outcome, evidence=payload.evidence)
    )
    audit.log(
        session,
        actor.id,
        f"payment_review_{payload.action}",
        entity="payment",
        entity_id=payment.id,
        meta={"outcome": outcome, "amount": payment.amount},
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "شماره مرجع تکراری است") from exc
    return {"id": payment.id, "outcome": outcome, "order_status": order.status if order else None}
