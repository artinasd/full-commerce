"""IRR operating statements by store-local event date, without floats or repricing."""

from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Category, InventoryItem, Order, OrderLine, Payment, Plan, Product, ProductCategory
from app.services.preferences import Preferences

PAID = (
    Order.paid_at.is_not(None),
    Order.currency == "IRR",
    Order.status.not_in(("payment_review", "cancelled", "expired", "pending_payment")),
)
TOTALS = (
    "gross",
    "discount",
    "refund",
    "net",
    "shipping",
    "tax",
    "collected",
    "units",
    "sold",
    "returned",
    "orders",
    "known_cost",
    "unknown_cost",
    "unknown_reversal",
)
DIMENSIONS = ("products", "categories", "brands")


def interval(start: date, end: date):
    if not 2000 <= start.year <= end.year <= 2100 or not 0 <= (end - start).days < 366:
        raise HTTPException(422, "بازهٔ گزارش باید بین ۱ تا ۳۶۶ روز باشد")
    tz = ZoneInfo(get_settings().store.timezone)
    return (
        datetime.combine(start, time.min, tz).astimezone(UTC),
        datetime.combine(end + timedelta(days=1), time.min, tz).astimezone(UTC),
        tz,
    )


def local_day(stamp, tz):
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    return stamp.astimezone(tz).date().isoformat()


def totals(row):
    result = {k: row[k] for k in TOTALS}
    known = not (row["unknown_cost"] or row["unknown_reversal"])
    result.update(
        cost=row["known_cost"] if known else None, profit=row["net"] - row["known_cost"] if known else None
    )
    return result


def transport(value):
    # Text keeps both spreadsheet cells and JS exact, even beyond IEEE-754.
    if isinstance(value, dict):
        return {key: transport(v) for key, v in value.items()}
    if isinstance(value, list):
        return [transport(v) for v in value]
    if type(value) is int:
        return str(value)
    return value


async def events(db: AsyncSession, start: date, end: date):
    lo, hi, tz = interval(start, end)
    line = OrderLine
    cat = (
        select(Category.name)
        .join(ProductCategory, ProductCategory.category_id == Category.id)
        .where(ProductCategory.product_id == Product.id)
        .order_by(Category.sort_order, Category.id)
        .limit(1)
        .correlate(Product)
        .scalar_subquery()
    )
    stmt = (
        select(
            Order.id,
            Order.paid_at,
            Order.is_cart,
            Order.discount_irr,
            Order.user_id,
            Order.payment_method,
            line.replacement,
            line.replacement_item_id,
            line.replacement_cost_irr,
            line.restocked,
            line.position,
            line.amount_irr,
            line.cost_irr,
            line.refunded_at,
            line.freight,
            line.cod_fee,
            line.tax,
            line.refunded_amount,
            line.campaign_discount_irr,
            line.product_name,
            line.fulfillment,
            Product.id.label("pid"),
            Product.name,
            Product.brand,
            cat.label("category"),
        )
        .select_from(Order)
        .join(line, line.order_id == Order.id)
        .join(Plan, Plan.id == line.plan_id)
        .join(Product, Product.id == Plan.product_id)
        .where(
            *PAID,
            or_(
                and_(Order.paid_at >= lo, Order.paid_at < hi),
                and_(line.refunded_at >= lo, line.refunded_at < hi),
                line.replacement_item_id.is_not(None),
            ),
        )
        .order_by(Order.paid_at, Order.id, line.position)
        .execution_options(yield_per=1000)
    )
    async for row in await db.stream(stmt):
        if row.replacement_item_id and isinstance(row.replacement, dict) and row.replacement.get("shipped_at"):
            day = local_day(datetime.fromisoformat(row.replacement["shipped_at"]), tz)
            if start.isoformat() <= day <= end.isoformat():
                # Swaps affect cost on dispatch and never generate another sale.
                old_cost = row.cost_irr if row.restocked else 0
                yield (
                    day,
                    row,
                    Counter(
                        known_cost=(row.replacement_cost_irr or 0) - (old_cost or 0),
                        unknown_cost=int(row.replacement_cost_irr is None),
                        unknown_reversal=int(old_cost is None),
                    ),
                )
        for stamp, sign in ((row.paid_at, 1), (row.refunded_at, -1)):
            if not stamp:
                continue
            day = local_day(stamp, tz)
            if not start.isoformat() <= day <= end.isoformat():
                continue
            sale = sign == 1
            total_freight = row.freight + (row.cod_fee or 0)
            base = row.amount_irr - total_freight - row.tax
            # The direct promotion discount belongs to its single unit.
            discount = (row.campaign_discount_irr if row.is_cart else row.discount_irr * (row.position == 1)) if sale else 0
            # A refunded key or damaged return still cost the store money.
            cost_effect = 1 if sale else (-1 if row.restocked else 0)
            if sale:
                ship_delta = total_freight
                collected_delta = row.amount_irr
            else:
                refunded_total = (
                    row.refunded_amount
                    if (row.refunded_amount is not None and (row.refunded_amount > 0 or row.campaign_discount_irr > 0))
                    else row.amount_irr
                )
                forfeited = max(0, row.amount_irr - refunded_total)
                ship_delta = -max(0, total_freight - forfeited)
                collected_delta = -refunded_total
            delta = Counter(
                gross=base + discount if sale else 0,
                discount=discount,
                refund=0 if sale else base,
                net=sign * base,
                shipping=ship_delta,
                tax=sign * row.tax,
                collected=collected_delta,
                units=sign,
                orders=int(sale and row.position == 1),
                sold=int(sale),
                returned=int(not sale),
                known_cost=cost_effect * (row.cost_irr or 0),
                unknown_cost=int(sale and row.cost_irr is None),
                unknown_reversal=int(cost_effect < 0 and row.cost_irr is None),
            )
            yield day, row, delta


def low_stock_query(limit: int):
    from app.services import inventory as inv_service

    stock = func.count(InventoryItem.id)
    return (
        select(Plan.id, Plan.sku, Product.name, Plan.name.label("variant"), stock.label("quantity"))
        .select_from(Plan)
        .join(Product, Product.id == Plan.product_id)
        .outerjoin(InventoryItem, and_(InventoryItem.plan_id == Plan.id, inv_service.sellable_stock()))
        .where(
            Plan.is_active,
            Product.is_active,
            Plan.fulfillment != "download",
            Plan.fulfillment.in_(get_settings().store.commerce.fulfillments),
        )
        .group_by(Plan.id, Product.name)
        .having(stock <= func.coalesce(Plan.low_stock_threshold, limit))
    )


async def inventory_stats(db, lo, hi):
    from app.models.operations import StockMovement as Move

    stock = await db.scalar(
        select(func.count()).select_from(InventoryItem).where(InventoryItem.status == "available")
    )
    delta = await db.execute(
        select(
            func.coalesce(func.sum(Move.delta), 0),
            func.coalesce(func.sum(case((Move.created_at >= hi, Move.delta), else_=0)), 0),
        ).where(Move.created_at >= lo, Move.to_warehouse_id.is_(None))
    )
    since_start, since_end = delta.one()
    return stock - int(since_start), stock - int(since_end)


async def report(db: AsyncSession, start: date, end: date, prefs: Preferences):
    lo, hi, _ = interval(start, end)
    total = Counter()
    daily = {(start + timedelta(days=i)).isoformat(): Counter() for i in range((end - start).days + 1)}
    groups = {key: defaultdict(Counter) for key in DIMENSIONS}
    names = {}
    buyers = Counter()
    stock_units = 0
    commerce = get_settings().store.commerce
    async for day, row, delta in events(db, start, end):
        daily[day].update(delta)
        total.update(delta)
        if delta["orders"]:
            buyers[row.user_id] += 1
        if row.fulfillment != "download":
            stock_units += delta["units"]
        names[row.pid] = row.product_name or row.name
        groups["products"][row.pid].update(delta)
        if commerce.categories:
            groups["categories"][row.category or "بدون دسته"].update(delta)
        if commerce.brands:
            groups["brands"][row.brand or "بدون برند"].update(delta)

    # Count customers first paying in the interval, including guest principals.
    first = (
        select(Order.user_id, func.min(Order.paid_at).label("first"))
        .where(*PAID, Order.paid_at < hi)
        .group_by(Order.user_id)
        .subquery()
    )
    new = set((await db.scalars(select(first.c.user_id).where(first.c.first >= lo))).all())
    total_row = totals(total)
    beginning, ending = await inventory_stats(db, lo, hi)
    denominator = beginning + ending
    total_row.update(
        new_customers=len(new.intersection(buyers)),
        repeat_customers=sum(uid not in new or count > 1 for uid, count in buyers.items()),
        average=(total["gross"] - total["discount"] + total["orders"] // 2) // total["orders"]
        if total["orders"]
        else None,
        opening=beginning,
        closing=ending,
        turnover=str((Decimal(2 * stock_units) / denominator).quantize(Decimal("0.001")))
        if denominator > 0
        else None,
    )
    abandoned = await db.scalar(
        select(func.count())
        .select_from(Order)
        .where(
            Order.is_cart,
            Order.currency == "IRR",
            Order.created_at >= lo,
            Order.created_at < hi,
            Order.paid_at.is_(None),
            Order.status.in_(("expired", "cancelled")),
        )
    )
    total_row["abandoned"] = abandoned
    settlements = defaultdict(Counter)
    stmt = select(Payment.gateway, Payment.kind, Payment.amount, Payment.currency).where(
        Payment.verified_at >= lo, Payment.verified_at < hi, Payment.status == "paid"
    )
    async for p in await db.stream(stmt.execution_options(yield_per=1000)):
        settlements[p.gateway, p.kind, p.currency].update(count=1, amount=p.amount)
    low = low_stock_query(prefs.low_stock)
    total_row["low_stock"] = await db.scalar(select(func.count()).select_from(low.subquery()))
    lows = [dict(r) for r in (await db.execute(low.order_by("quantity", Plan.id).limit(100))).mappings()]
    result = {
        "summary": total_row,
        "daily": [{"name": day, **totals(v)} for day, v in daily.items()],
        "settlements": [
            {"gateway": k[0], "kind": k[1], "currency": k[2], **v} for k, v in sorted(settlements.items())
        ],
        "stock": lows,
    }
    for group, rows in groups.items():
        result[group] = [
            {"name": names[k] if group == "products" else k, "key": k, **totals(v)}
            for k, v in sorted(rows.items(), key=lambda x: -x[1]["sold"])
        ]
    return transport(result)
