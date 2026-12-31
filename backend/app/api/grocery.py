"""Buyer and staff workflows for exact-quantity grocery orders."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.deps import get_current_user, require_permissions
from app.models.grocery import GroceryBatch, GroceryRequest, GroceryVariant
from app.models.models import InventoryItem, Order, Plan, Product, User
from app.services import audit, grocery, orders, shipping

router = APIRouter(tags=["grocery"], dependencies=[Depends(grocery.require_enabled)])
DB = Annotated[AsyncSession, Depends(get_session)]
Buyer = Annotated[User, Depends(get_current_user)]
Catalog = Annotated[User, Depends(require_permissions("catalog"))]
Inventory = Annotated[User, Depends(require_permissions("inventory"))]
Staff = Annotated[User, Depends(require_permissions("orders"))]
Page = Annotated[int, Query(ge=1, le=500_000)]


@router.get("/grocery/variants")
async def variants(session: DB, response: Response, plan_id: grocery.ID | None = None, page: Page = 1):
    response.headers["Cache-Control"] = "no-store"
    stmt = (
        select(GroceryVariant, Plan, Product).join(Plan, Plan.id == GroceryVariant.plan_id)
        .join(Product, Product.id == Plan.product_id)
        .where(Plan.is_active, Product.is_active, Plan.fulfillment == "physical")
        .order_by(GroceryVariant.plan_id).offset((page - 1) * 60).limit(60)
    )
    if plan_id:
        stmt = stmt.where(GroceryVariant.plan_id == plan_id)
    rows = (await session.execute(stmt)).all()
    counts = await grocery.variant_stock(session, [plan.id for _, plan, _ in rows])
    return [grocery.variant_view(offer, plan, product, counts[plan.id] > 0) for offer, plan, product in rows]


@router.put("/admin/grocery/variants/{plan_id}")
async def configure_variant(plan_id: grocery.ID, data: grocery.VariantIn, session: DB, actor: Catalog):
    plan = await session.get(Plan, plan_id, with_for_update=True)
    if not plan or plan.fulfillment != "physical":
        raise HTTPException(422, "یک مدل فیزیکی انتخاب کنید")
    row = await session.get(GroceryVariant, plan_id)
    if not row:
        if await session.scalar(
            select(InventoryItem.id).where(
                InventoryItem.plan_id == plan_id, InventoryItem.status.in_(("available", "reserved")),
            ).limit(1)
        ):
            raise HTTPException(409, "برای این مدل موجودی عادی یا رزرو فعال وجود دارد")
        row = GroceryVariant(plan_id=plan_id)
        session.add(row)
    elif row.unit != data.unit and await session.scalar(
        select(GroceryBatch.id).where(GroceryBatch.plan_id == plan_id).limit(1)
    ):
        raise HTTPException(409, "واحد کالا پس از ثبت بسته قابل تغییر نیست")
    row.unit = data.unit
    row.minimum = grocery.as_scaled(data.minimum)
    row.maximum = grocery.as_scaled(data.maximum)
    row.increment = grocery.as_scaled(data.increment)
    audit.log(session, actor.id, "grocery_variant_configured", entity="plan", entity_id=plan_id)
    await session.commit()
    product = await session.get(Product, plan.product_id)
    counts = await grocery.variant_stock(session, [plan_id])
    return grocery.variant_view(row, plan, product, counts[plan_id] > 0)


def batch_view(batch: GroceryBatch) -> dict:
    return {
        "id": batch.id, "label": batch.label, "plan_id": batch.plan_id, "quarantined": batch.quarantined,
        "quantity": grocery.format_quantity(batch.received), "remaining": grocery.format_quantity(batch.remaining),
        "expires_on": batch.expires_on,
    }


@router.get("/admin/grocery/batches/{plan_id}")
async def batches(plan_id: grocery.ID, session: DB, actor: Inventory, response: Response, page: Page = 1):
    response.headers["Cache-Control"] = "private, no-store"
    results = await session.scalars(
        select(GroceryBatch).where(GroceryBatch.plan_id == plan_id)
        .order_by(GroceryBatch.created_at.desc(), GroceryBatch.id).offset((page - 1) * 60).limit(60)
    )
    return [batch_view(row) for row in results]


@router.post("/admin/grocery/batches", status_code=201)
async def add_batch(data: grocery.BatchIn, session: DB, actor: Inventory):
    offer = await session.get(GroceryVariant, data.plan_id, with_for_update=True)
    if not offer:
        raise HTTPException(404, "ابتدا فروش خواربار را برای مدل پیکربندی کنید")
    quantity = grocery.as_scaled(data.quantity)
    if not quantity or (offer.unit == "each" and quantity % grocery.SCALE):
        raise HTTPException(422, "مقدار موجودی معتبر نیست")
    if data.expires_on and data.expires_on <= grocery.today():
        raise HTTPException(422, "تاریخ انقضا باید در آینده باشد")
    batch = GroceryBatch(
        plan_id=offer.plan_id, label=data.label, received=quantity, remaining=quantity, expires_on=data.expires_on,
    )
    session.add(batch)
    await session.flush()
    audit.log(session, actor.id, "grocery_batch_received", entity="grocery_batch", entity_id=batch.id)
    await session.commit()
    return batch_view(batch)


@router.post("/admin/grocery/batches/{batch_id}/quarantine")
async def quarantine(batch_id: grocery.ID, session: DB, actor: Inventory):
    batch = await session.get(GroceryBatch, batch_id, with_for_update=True)
    if not batch:
        raise HTTPException(404, "بسته پیدا نشد")
    batch.quarantined = True
    audit.log(session, actor.id, "grocery_batch_quarantined", entity="grocery_batch", entity_id=batch.id)
    await session.commit()
    return batch_view(batch)


async def list_requests(session: DB, page: int, buyer_id: str | None = None, state: str | None = None):
    stmt = (
        select(GroceryRequest, Order.status).outerjoin(Order, Order.id == GroceryRequest.order_id)
        .order_by(GroceryRequest.created_at.desc(), GroceryRequest.id)
        .offset((page - 1) * 30).limit(30)
    )
    if buyer_id:
        stmt = stmt.where(GroceryRequest.user_id == buyer_id)
    if state:
        stmt = stmt.where(GroceryRequest.state == state)
    return [grocery.request_view(row, order_status=status) for row, status in await session.execute(stmt)]


@router.get("/account/grocery")
async def my_requests(session: DB, buyer: Buyer, response: Response, page: Page = 1):
    response.headers["Cache-Control"] = "private, no-store"
    return await list_requests(session, page, buyer.id)


@router.get("/account/grocery/{request_id}")
async def read_request(request_id: grocery.ID, session: DB, buyer: Buyer, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    request = await grocery.request_for(session, request_id, buyer_id=buyer.id)
    order = await session.get(Order, request.order_id) if request.order_id else None
    return grocery.request_view(request, order_status=order.status if order else None)


@router.post("/account/grocery", status_code=201)
async def create_request(data: grocery.RequestIn, session: DB, buyer: Buyer):
    await session.get(User, buyer.id, with_for_update=True)
    request = await grocery.create_request(session, buyer.id, data)
    await session.commit()
    return grocery.request_view(request)


@router.post("/account/grocery/{request_id}/approve")
async def approve(request_id: grocery.ID, data: grocery.RevisionIn, session: DB, buyer: Buyer):
    request = await grocery.request_for(session, request_id, buyer_id=buyer.id, lock=True)
    grocery.check_state(request, ("picked",), data.revision)
    if not await grocery.hold_valid(session, request, grocery.today(), lock=True):
        raise HTTPException(409, "موجودی آماده‌شده دیگر قابل عرضه نیست")
    await grocery.transition(session, request, data.revision, state="approved")
    await session.commit()
    return grocery.request_view(request)


async def cancel(session: DB, request: GroceryRequest, revision: int):
    grocery.check_state(request, grocery.OPEN, revision)
    await grocery.transition(session, request, revision, state="cancelled")
    await grocery.unallocate(session, request)


@router.post("/account/grocery/{request_id}/cancel")
async def cancel_request(request_id: grocery.ID, data: grocery.RevisionIn, session: DB, buyer: Buyer):
    request = await grocery.request_for(session, request_id, buyer_id=buyer.id, lock=True)
    await cancel(session, request, data.revision)
    await session.commit()
    return grocery.request_view(request)


@router.get("/admin/grocery/requests")
async def pending_requests(
    session: DB, actor: Staff, response: Response, page: Page = 1,
    state: Literal["requested", "picked", "approved", "ordered", "packed", "shipped", "delivered",
                   "expired", "cancelled"] | None = None,
):
    response.headers["Cache-Control"] = "private, no-store"
    return await list_requests(session, page, state=state)


@router.put("/admin/grocery/requests/{request_id}/pick")
async def pick(request_id: grocery.ID, data: grocery.PickIn, session: DB, actor: Staff):
    request = await grocery.request_for(session, request_id, lock=True)
    await grocery.pick(session, request, data)
    audit.log(session, actor.id, "grocery_request_picked", entity="grocery_request", entity_id=request_id)
    await session.commit()
    return grocery.request_view(request)


@router.post("/admin/grocery/requests/{request_id}/cancel")
async def decline(request_id: grocery.ID, data: grocery.RevisionIn, session: DB, actor: Staff):
    request = await grocery.request_for(session, request_id, lock=True)
    await cancel(session, request, data.revision)
    audit.log(session, actor.id, "grocery_request_declined", entity="grocery_request", entity_id=request_id)
    await session.commit()
    return grocery.request_view(request)


class Fulfill(grocery.RevisionIn):
    action: Literal["pack", "ship", "deliver"]
    courier: str | None = Field(default=None, min_length=2, max_length=80)
    tracking: str | None = Field(default=None, min_length=2, max_length=100)


@router.post("/admin/grocery/requests/{request_id}/fulfill")
async def fulfill(request_id: grocery.ID, data: Fulfill, session: DB, actor: Staff):
    request = await grocery.request_for(session, request_id)
    order = await orders._lock_order(session, request.order_id) if request.order_id else None
    request = await grocery.request_for(session, request_id, lock=True)
    if not order or not order.shipment or not (
        order.paid_at or order.payment_method == "cod" and any(p.status == "cod_pending" for p in order.payments)
    ):
        raise HTTPException(409, "سفارش آمادهٔ بسته‌بندی نیست")
    stage = {"pack": ("ordered", "packed"), "ship": ("packed", "shipped"), "deliver": ("shipped", "delivered")}
    before, after = stage[data.action]
    grocery.check_state(request, (before,), data.revision)
    remaining = [line for line in order.lines if not line.refunded_at]
    expected = "shipped" if data.action == "deliver" else "processing"
    if not remaining or any(line.status != expected for line in remaining):
        raise HTTPException(409, "وضعیت ردیف‌های سفارش تغییر کرده است")
    if not await grocery.hold_valid(
        session, request, grocery.today(), lock=True, plan_ids={line.plan_id for line in remaining},
    ):
        raise HTTPException(409, "بستهٔ منقضی یا قرنطینه شده است. سفارش را بررسی کنید")
    if data.action == "ship" and not (data.courier and data.tracking):
        raise HTTPException(422, "پیک و شمارهٔ رهگیری را ثبت کنید")
    if data.action == "deliver" and not order.paid_at:
        raise HTTPException(409, "وصول وجه را در سفارش ثبت کنید")
    now = datetime.now(UTC)
    updates = {"courier": data.courier} if data.action == "ship" else {}
    await grocery.transition(session, request, data.revision, state=after, **updates)
    if data.action in {"ship", "deliver"}:
        for line in remaining:
            line.status = after
            if data.action == "ship":
                line.shipped_at, line.carrier, line.tracking = now, data.courier, data.tracking
            else:
                line.delivered_at = now
        shipping.summarize(order, now)
        shipping.notify(session, order, after)
    audit.log(session, actor.id, "grocery_order_" + after, entity="order", entity_id=order.id)
    await session.commit()
    return grocery.request_view(request, order_status=order.status)
