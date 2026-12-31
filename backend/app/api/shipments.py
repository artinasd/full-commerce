"""Manual fulfillment and returns for individually allocated physical units."""

from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin import _notify_restock
from app.core.db import get_session
from app.core.deps import require_permissions
from app.models import InventoryItem, Order, OrderLine, Plan, User
from app.services import audit, industry, orders, shipping

router = APIRouter(tags=["shipping"])


class ReturnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=3, max_length=400)


class Fulfill(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    action: Literal["ship", "deliver", "approve", "decline", "receive"]
    carrier: str | None = Field(default=None, min_length=1, max_length=80)
    tracking: str | None = Field(default=None, min_length=1, max_length=100)
    reply: str | None = Field(default=None, min_length=3, max_length=400)
    restock: bool = False


async def physical_unit(session: AsyncSession, order_id: str, line_id: str,
                        owner: User | None = None) -> tuple[Order, OrderLine]:
    order = await orders._lock_order(session, order_id)
    if not order or not order.shipment or (owner and order.user_id != owner.id):
        raise HTTPException(404, "Shipment unavailable")
    line = next((row for row in order.lines if row.id == line_id and row.fulfillment == "physical"), None)
    if not line:
        raise HTTPException(404, "Physical item unavailable")
    if not order.paid_at or line.refunded_at or not any(p.status == "paid" for p in order.payments):
        raise HTTPException(409, "Item is not paid")
    return order, line


async def save(session: AsyncSession, order: Order, line: OrderLine, actor: User, now: datetime):
    shipping.summarize(order, now)
    shipping.notify(session, order, line.status)
    audit.log(session, actor.id, "shipping_" + line.status, entity="order_line",
              entity_id=line.id, meta={"restocked": line.restocked})
    await session.commit()
    return {"status": order.status, "line_status": line.status}


@router.post("/orders/{order_id}/lines/{line_id}/return")
async def request_return(
    order_id: str, line_id: str, payload: ReturnRequest,
    user: User = Depends(shipping.order_user), session: AsyncSession = Depends(get_session),
):
    order, line = await physical_unit(session, order_id, line_id, user)
    now = datetime.now(UTC)
    days = order.shipment.return_days
    if (line.status != "delivered" or not days or not line.delivered_at
            or now >= orders._as_utc(line.delivered_at) + timedelta(days=days)):
        raise HTTPException(409, "Item outside the return window")
    line.status, line.return_reason = "return_requested", payload.reason
    return await save(session, order, line, user, now)


TRANSITIONS = {
    "ship": ("processing", "shipped"),
    "deliver": ("shipped", "delivered"),
    "approve": ("return_requested", "return_approved"),
    "decline": ("return_requested", "return_declined"),
    "receive": ("return_approved", "returned"),
}


@router.post("/admin/orders/{order_id}/lines/{line_id}/shipping")
async def fulfill(
    order_id: str, line_id: str, payload: Fulfill,
    admin: User = Depends(require_permissions("orders")), session: AsyncSession = Depends(get_session),
):
    order, line = await physical_unit(session, order_id, line_id)
    action = payload.action
    expected, target = TRANSITIONS[action]
    if line.status != expected:
        raise HTTPException(409, "Invalid shipping transition")
    now = datetime.now(UTC)
    if action == "ship":
        await industry.require_dispatchable(session, line)
        if not payload.carrier or not payload.tracking:
            raise HTTPException(422, "Carrier and tracking required")
        line.carrier, line.tracking, line.shipped_at = payload.carrier, payload.tracking, now
    elif action == "deliver":
        line.delivered_at = now
    elif action in {"approve", "decline"}:
        if not payload.reply:
            raise HTTPException(422, "Supply instructions or a reason")
        line.return_reply = payload.reply
    else:
        item = await session.get(InventoryItem, line.inventory_item_id, with_for_update=True, populate_existing=True)
        if not item or item.order_id != order.id or item.status != "sold":
            raise HTTPException(409, "Original unit unavailable")
        restock = payload.restock and (not item.expires_on or item.expires_on >= industry.today())
        line.returned_at, line.restocked = now, restock
        if restock:
            item.status, item.order_id, item.sold_at = "available", None, None
            await _notify_restock(session, await session.get(Plan, line.plan_id), 1)
        else:
            item.status = "disabled"
    line.status = target
    return await save(session, order, line, admin, now)
