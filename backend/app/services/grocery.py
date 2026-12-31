"""Grocery quantities use integer thousandths of the selling unit."""

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import and_, case, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.money import MAX_IRR
from app.models.grocery import GroceryAllocation, GroceryBatch, GroceryRequest, GroceryVariant
from app.models.models import Order, Plan, Product

SCALE = 1000
LABELS = {"kg": "کیلوگرم", "l": "لیتر", "each": "عدد"}
Input = ConfigDict(extra="forbid", str_strip_whitespace=True)
Quantity = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,5})(\.[0-9]{1,3})?$", strict=True)]
ID = Annotated[str, Field(min_length=1, max_length=36)]
OPEN = ("requested", "picked", "approved")


def enabled() -> bool:
    store = get_settings().store
    return "grocery" in store.commerce.industries and "physical" in store.commerce.fulfillments


def require_enabled() -> None:
    if not enabled():
        raise HTTPException(404, "امکانات خواربار فعال نیست")


def today() -> date:
    return datetime.now(ZoneInfo(get_settings().store.timezone)).date()


def as_scaled(value: str) -> int:
    whole, _, fraction = value.partition(".")
    return int(whole) * SCALE + int(fraction.ljust(3, "0"))


def format_quantity(value: int) -> str:
    whole, fraction = divmod(value, SCALE)
    suffix = f".{fraction:03d}".rstrip("0") if fraction else ""
    return f"{whole}{suffix}"


def amount(quantity: int, unit_price: int) -> int:
    return (unit_price * quantity + SCALE // 2) // SCALE


class VariantIn(BaseModel):
    model_config = Input
    unit: Literal["kg", "l", "each"]
    minimum: Quantity
    maximum: Quantity
    increment: Quantity

    @model_validator(mode="after")
    def valid_increment(self):
        step, lower, upper = map(as_scaled, (self.increment, self.minimum, self.maximum))
        if not step or not lower or lower > upper or lower % step or upper % step:
            raise ValueError("حداقل و حداکثر باید مضرب مثبت گام مقدار باشند")
        if self.unit == "each" and step % SCALE:
            raise ValueError("کالاهای عددی به گام صحیح نیاز دارند")
        return self


class BatchIn(BaseModel):
    model_config = Input
    plan_id: ID
    label: str = Field(min_length=1, max_length=100)
    quantity: Quantity
    expires_on: date | None = None


class RequestItem(BaseModel):
    model_config = Input
    plan_id: ID
    quantity: Quantity


class RequestIn(BaseModel):
    model_config = Input
    items: list[RequestItem] = Field(min_length=1, max_length=24)
    substitutes: bool = Field(default=False, strict=True)


class PickItem(RequestItem):
    requested_plan_id: ID


class RevisionIn(BaseModel):
    model_config = Input
    revision: int = Field(ge=1, strict=True)


class PickIn(RevisionIn):
    items: list[PickItem] = Field(min_length=1, max_length=24)


def quantity_for(offer: GroceryVariant, value: str, *, actual: bool = False) -> int:
    quantity = as_scaled(value)
    # Scale readings can use the full precision for kg/l. Buyer requests and
    # individual units follow the configured steps.
    if not offer.minimum <= quantity <= offer.maximum or (
        (not actual or offer.unit == "each") and quantity % offer.increment
    ):
        raise HTTPException(422, "مقدار خارج از محدوده یا نامنطبق با گام سفارش است")
    return quantity


def sellable(on: date):
    return (
        ~GroceryBatch.quarantined,
        GroceryBatch.remaining > 0,
        or_(GroceryBatch.expires_on.is_(None), GroceryBatch.expires_on > on),
    )


def stock_expression(ordinary_stock):
    """Report available minimum-size portions through existing catalog facets."""
    remaining = (
        select(func.coalesce(func.sum(GroceryBatch.remaining), 0))
        .where(GroceryBatch.plan_id == Plan.id, *sellable(today()))
        .correlate(Plan)
        .scalar_subquery()
    )
    minimum = (
        select(GroceryVariant.minimum).where(GroceryVariant.plan_id == Plan.id)
        .correlate(Plan).scalar_subquery()
    )
    portions = remaining // minimum if enabled() else 0
    return case((minimum.is_not(None), portions), else_=ordinary_stock)


async def variant_stock(session: AsyncSession, plan_ids: list[str]) -> dict[str, int]:
    if not plan_ids:
        return {}
    query = (
        select(GroceryVariant.plan_id, GroceryVariant.minimum, func.coalesce(func.sum(GroceryBatch.remaining), 0))
        .outerjoin(GroceryBatch, and_(GroceryVariant.plan_id == GroceryBatch.plan_id, *sellable(today())))
        .where(GroceryVariant.plan_id.in_(plan_ids))
        .group_by(GroceryVariant.plan_id, GroceryVariant.minimum)
    )
    return {pid: remaining // minimum if enabled() else 0 for pid, minimum, remaining in await session.execute(query)}


async def offers(session: AsyncSession, plan_ids: set[str], *, lock: bool = False) -> dict:
    query = (
        select(GroceryVariant, Plan, Product)
        .join(Plan, Plan.id == GroceryVariant.plan_id)
        .join(Product, Product.id == Plan.product_id)
        .where(GroceryVariant.plan_id.in_(plan_ids))
        .order_by(GroceryVariant.plan_id)
    )
    if lock:
        query = query.with_for_update()
    return {plan.id: (offer, plan, product) for offer, plan, product in await session.execute(query)}


def require_offer(data):
    if not data:
        raise HTTPException(404, "گزینه فروش خواربار پیدا نشد")
    offer, plan, product = data
    if not plan.is_active or not product.is_active or plan.fulfillment != "physical":
        raise HTTPException(409, "این کالا در حال حاضر قابل خرید نیست")
    return offer, plan, product


def variant_view(offer: GroceryVariant, plan: Plan, product: Product, available: bool) -> dict:
    return {
        "plan_id": plan.id, "plan_name": plan.name, "product_name": product.name, "slug": product.slug,
        "unit": offer.unit, "unit_price": plan.price_irr, "available": available,
        **{key: format_quantity(getattr(offer, key)) for key in ("minimum", "maximum", "increment")},
    }


def request_view(request: GroceryRequest, *, order_status: str | None = None) -> dict:
    return {
        "id": request.id,
        "order_id": request.order_id,
        "order_status": order_status,
        "state": request.state,
        "revision": request.revision,
        "requested": request.requested,
        "proposal": request.proposal,
        "substitutes": request.substitutes,
        "courier": request.courier,
        "expires_at": request.expires_at.replace(tzinfo=UTC),
    }


async def request_for(
    session: AsyncSession, request_id: str, *, buyer_id: str | None = None, lock: bool = False,
) -> GroceryRequest:
    query = select(GroceryRequest).where(GroceryRequest.id == request_id)
    if buyer_id:
        query = query.where(GroceryRequest.user_id == buyer_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    request = await session.scalar(query)
    if not request:
        raise HTTPException(404, "درخواست آماده‌سازی پیدا نشد")
    return request


async def transition(session: AsyncSession, request: GroceryRequest, revision: int, **values) -> None:
    result = await session.execute(
        update(GroceryRequest)
        .where(GroceryRequest.id == request.id, GroceryRequest.revision == revision)
        .values(revision=revision + 1, **values)
    )
    if result.rowcount != 1:
        raise HTTPException(409, "درخواست تغییر کرده است. صفحه را بازخوانی کنید")


def check_state(request: GroceryRequest, states: tuple[str, ...], revision: int) -> None:
    if request.state not in states or request.revision != revision or (
        request.state in OPEN and request.expires_at.replace(tzinfo=UTC) <= datetime.now(UTC)
    ):
        raise HTTPException(409, "نسخهٔ فعلی یا مهلت درخواست معتبر نیست")


def unique_ids(ids: list[str]) -> set[str]:
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "کالای تکراری انتخاب شده است")
    return set(ids)


async def create_request(session: AsyncSession, buyer_id: str, data: RequestIn) -> GroceryRequest:
    ids = unique_ids([row.plan_id for row in data.items])
    if len(ids) > get_settings().store.commerce.max_cart_units:
        raise HTTPException(422, "تعداد ردیف‌ها بیشتر از ظرفیت سفارش است")
    currently_open = await session.scalar(
        select(func.count()).select_from(GroceryRequest).where(
            GroceryRequest.user_id == buyer_id, GroceryRequest.state.in_(OPEN),
            GroceryRequest.expires_at > datetime.now(UTC),
        )
    )
    if currently_open >= 5:
        raise HTTPException(409, "پنج درخواست آماده‌سازی باز دارید")
    data_by_id = await offers(session, ids)
    available = await variant_stock(session, list(ids))
    requested = []
    for item in data.items:
        offer, plan, product = require_offer(data_by_id.get(item.plan_id))
        quantity = quantity_for(offer, item.quantity)
        if available.get(plan.id, 0) <= 0:
            raise HTTPException(409, "موجودی کالا کافی نیست")
        estimated = amount(quantity, plan.price_irr)
        if not 0 < estimated <= MAX_IRR:
            raise HTTPException(409, "مبلغ برآورد کالا معتبر نیست")
        requested.append({
            **variant_view(offer, plan, product, True), "quantity": format_quantity(quantity),
            "amount_irr": estimated,
        })
    request = GroceryRequest(
        user_id=buyer_id, requested=requested, substitutes=data.substitutes, state="requested",
        revision=1, expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    session.add(request)
    await session.flush()
    return request


async def unallocate(session: AsyncSession, request: GroceryRequest) -> None:
    rows = (await session.execute(
        select(GroceryAllocation.batch_id, GroceryAllocation.quantity)
        .where(GroceryAllocation.request_id == request.id).order_by(GroceryAllocation.batch_id)
    )).all()
    for batch_id, quantity in rows:
        await session.execute(
            update(GroceryBatch).where(GroceryBatch.id == batch_id)
            .values(remaining=GroceryBatch.remaining + quantity)
        )
    await session.execute(delete(GroceryAllocation).where(GroceryAllocation.request_id == request.id))


async def pick(session: AsyncSession, request: GroceryRequest, data: PickIn) -> None:
    check_state(request, ("requested", "picked"), data.revision)
    offered_ids = unique_ids([row.plan_id for row in data.items])
    requested_ids = unique_ids([row.requested_plan_id for row in data.items])
    old = {row["plan_id"]: row for row in request.requested}
    if set(old) != requested_ids:
        raise HTTPException(422, "برای هر کالای درخواستی یک مقدار مشخص کنید")
    variants = await offers(session, offered_ids, lock=True)
    rows, quantities = [], {}
    for item in data.items:
        offer, plan, product = require_offer(variants.get(item.plan_id))
        if item.plan_id != item.requested_plan_id and not request.substitutes:
            raise HTTPException(409, "مشتری کالای جایگزین را مجاز نکرده است")
        original = old[item.requested_plan_id]
        if offer.unit != original["unit"]:
            raise HTTPException(409, "کالای جایگزین باید واحد اندازه‌گیری یکسانی داشته باشد")
        quantity = quantity_for(offer, item.quantity, actual=True)
        picked_amount = amount(quantity, plan.price_irr)
        if not 0 < picked_amount <= MAX_IRR:
            raise HTTPException(409, "مبلغ نهایی کالا معتبر نیست")
        rows.append({
            **variant_view(offer, plan, product, True), "quantity": format_quantity(quantity),
            "amount_irr": picked_amount, "requested_plan_id": item.requested_plan_id,
        })
        quantities[plan.id] = quantity
    if sum(row["amount_irr"] for row in rows) > MAX_IRR:
        raise HTTPException(409, "مبلغ کل از سقف مجاز بیشتر است")
    await transition(
        session, request, data.revision, proposal=rows, state="picked",
        expires_at=datetime.now(UTC) + timedelta(hours=2),
    )
    await unallocate(session, request)
    batches = await session.scalars(
        select(GroceryBatch)
        .where(GroceryBatch.plan_id.in_(offered_ids), *sellable(today()))
        .order_by(GroceryBatch.plan_id, GroceryBatch.expires_on.asc().nulls_last(), GroceryBatch.id)
        .with_for_update().execution_options(populate_existing=True)
    )
    for batch in batches:
        take = min(quantities[batch.plan_id], batch.remaining)
        if not take:
            continue
        result = await session.execute(
            update(GroceryBatch).where(GroceryBatch.id == batch.id, GroceryBatch.remaining >= take,
                                       *sellable(today())).values(remaining=GroceryBatch.remaining - take)
        )
        if result.rowcount != 1:
            raise HTTPException(409, "موجودی بسته تغییر کرد. دوباره تلاش کنید")
        session.add(GroceryAllocation(request_id=request.id, batch_id=batch.id, quantity=take))
        quantities[batch.plan_id] -= take
    if any(quantities.values()):
        raise HTTPException(409, "موجودی قابل مصرف برای مقادیر انتخاب‌شده کافی نیست")
    await session.flush()


async def hold_valid(
    session: AsyncSession, request: GroceryRequest, on: date, *, lock: bool = False, plan_ids: set[str] | None = None,
) -> bool:
    query = (
        select(GroceryAllocation, GroceryBatch)
        .join(GroceryBatch, GroceryBatch.id == GroceryAllocation.batch_id)
        .where(GroceryAllocation.request_id == request.id)
        .order_by(GroceryBatch.plan_id, GroceryBatch.expires_on.asc().nulls_last(), GroceryBatch.id)
    )
    if plan_ids is not None:
        query = query.where(GroceryBatch.plan_id.in_(plan_ids))
    if lock:
        query = query.with_for_update()
    amounts = Counter()
    for allocation, batch in await session.execute(query):
        if batch.quarantined or (batch.expires_on and batch.expires_on <= on):
            return False
        amounts[batch.plan_id] += allocation.quantity
    expected = {
        row["plan_id"]: as_scaled(row["quantity"]) for row in request.proposal or []
        if plan_ids is None or row["plan_id"] in plan_ids
    }
    return bool(expected) and amounts == expected


async def checkout_request(
    session: AsyncSession, request_id: str | None, buyer_id: str | None, plan_ids: list[str], *, lock: bool,
) -> GroceryRequest | None:
    if not request_id:
        configured = await session.scalar(
            select(GroceryVariant.plan_id).where(GroceryVariant.plan_id.in_(plan_ids)).limit(1)
        )
        if configured:
            raise HTTPException(409, "کالای خواربار نیاز به تأیید مقدار نهایی دارد")
        return None
    require_enabled()
    if not buyer_id:
        raise HTTPException(403, "برای خرید خواربار وارد حساب شوید")
    request = await request_for(session, request_id, buyer_id=buyer_id, lock=lock)
    check_state(request, ("approved",), request.revision)
    if set(plan_ids) != {row["plan_id"] for row in request.proposal or []}:
        raise HTTPException(409, "کالاهای سبد با پیشنهاد تأییدشده یکسان نیست")
    return request


async def for_order(session: AsyncSession, order_id: str, *, lock: bool = False) -> GroceryRequest | None:
    query = select(GroceryRequest).where(GroceryRequest.order_id == order_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return await session.scalar(query)


def delivery_day(delivery: dict, *, require_slot: bool) -> date:
    day = today()
    for group in delivery.get("groups", {}).values():
        if group["kind"] not in {"scheduled", "pickup"} and require_slot:
            raise HTTPException(409, "برای خواربار یک روش ارسال زمان‌بندی‌شده یا دریافت حضوری انتخاب کنید")
        if group["kind"] == "scheduled" and not group.get("slot_date") and require_slot:
            raise HTTPException(409, "بازهٔ تحویل را انتخاب کنید")
        if group.get("slot_date"):
            day = max(day, date.fromisoformat(group["slot_date"]))
    return day


async def release_order(session: AsyncSession, order: Order, *, restock: bool = True) -> None:
    request = await for_order(session, order.id, lock=True)
    if request and request.state in {"ordered", "packed", "shipped"}:
        can_restock = restock and request.state == "ordered"
        await transition(session, request, request.revision, state="cancelled")
        if can_restock:
            await unallocate(session, request)


async def expire_requests(session: AsyncSession) -> int:
    if not enabled():
        return 0
    requests = list(await session.scalars(
        select(GroceryRequest)
        .where(GroceryRequest.state.in_(OPEN), GroceryRequest.expires_at <= datetime.now(UTC))
        .order_by(GroceryRequest.expires_at).limit(100).with_for_update(skip_locked=True)
    ))
    for request in requests:
        await transition(session, request, request.revision, state="expired")
        await unallocate(session, request)
    await session.commit()
    return len(requests)


async def seed_fixture(session: AsyncSession, plan: Plan, config: dict) -> None:
    """Load disposable extension data alongside the shared catalog seed."""
    if not enabled() or plan.fulfillment != "physical":
        raise ValueError("Grocery fixture requires enabled physical fulfillment")
    values = VariantIn.model_validate({key: value for key, value in config.items() if key != "batches"})
    variant = await session.get(GroceryVariant, plan.id)
    if not variant:
        variant = GroceryVariant(
            plan_id=plan.id, unit=values.unit, minimum=as_scaled(values.minimum),
            maximum=as_scaled(values.maximum), increment=as_scaled(values.increment),
        )
        session.add(variant)
        await session.flush()
    for data in config.get("batches", []):
        days = data.get("shelf_life_days")
        batch = BatchIn(
            plan_id=plan.id, label=data["label"], quantity=data["quantity"],
            expires_on=today() + timedelta(days=days) if days is not None else None,
        )
        quantity = as_scaled(batch.quantity)
        if not quantity or (variant.unit == "each" and quantity % SCALE) or (days is not None and days <= 0):
            raise ValueError("Invalid fixture lot quantity or shelf life")
        if not await session.scalar(
            select(GroceryBatch.id).where(GroceryBatch.plan_id == plan.id, GroceryBatch.label == batch.label).limit(1)
        ):
            session.add(GroceryBatch(
                plan_id=plan.id, label=batch.label, received=quantity, remaining=quantity, expires_on=batch.expires_on,
            ))
