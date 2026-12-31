"""Physical adjustments and per-location availability over the checkout unit pool."""

from fastapi import HTTPException
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.money import MAX_IRR, report_amount, report_sum
from app.models import InventoryItem as Item
from app.models import Plan, Product, StockMovement, Warehouse
from app.services import audit, inventory
from app.services.preferences import preferences


async def require_depot(session, key):
    if key != "main" and (
        not (await preferences(session)).multi_warehouse or not await session.get(Warehouse, key)
    ):
        raise HTTPException(409, "این انبار فعال نیست")


async def stock_count(session, plan_id, warehouse_id="main"):
    return await session.scalar(
        select(func.count(Item.id)).where(
            Item.plan_id == plan_id, Item.warehouse_id == warehouse_id, Item.status == "available"
        )
    )


async def adjust_stock(
    session: AsyncSession,
    plan_id: str,
    kind: str,
    quantity: int,
    reason: str,
    actor_id: str,
    warehouse_id: str = "main",
    *,
    expected_available: int | None = None,
    to_warehouse_id: str | None = None,
    supplier: str | None = None,
    receipt: str | None = None,
    unit_cost_irr: int | None = None,
) -> StockMovement:
    from app.api.admin import _notify_restock

    if kind not in {"add", "return", "purchase", "correct", "transfer", "damage", "loss", "decrease"}:
        raise HTTPException(422, "نوع تغییر نامعتبر است")
    if (
        type(quantity) is not int
        or not (int(kind != "correct") <= quantity <= 2_000_000_000)
        or not 1 <= len(reason.strip()) <= 300
    ):
        raise HTTPException(422, "تعداد یا دلیل تغییر نامعتبر است")
    if kind == "transfer":
        if not to_warehouse_id or to_warehouse_id == warehouse_id:
            raise HTTPException(422, "انبار مقصد دیگری انتخاب کنید")
        await require_depot(session, to_warehouse_id)
    elif to_warehouse_id:
        raise HTTPException(422, "انبار مقصد فقط برای انتقال مجاز است")
    if kind == "purchase":
        if not supplier or not receipt or unit_cost_irr is None or not 0 <= unit_cost_irr <= MAX_IRR:
            raise HTTPException(422, "تأمین‌کننده، شماره رسید و بهای واحد را وارد کنید")
    elif supplier or receipt or unit_cost_irr is not None:
        raise HTTPException(422, "اطلاعات خرید فقط برای رسید خرید مجاز است")
    await require_depot(session, warehouse_id)
    # Match the checkout lock order. SQLite ignores SELECT FOR UPDATE.
    if session.get_bind().dialect.name == "sqlite":
        await session.execute(update(Plan).where(Plan.id == plan_id).values(is_active=Plan.is_active))
    plan = await session.scalar(
        select(Plan)
        .join(Product)
        .where(Plan.id == plan_id, Plan.fulfillment == "physical")
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not plan or "physical" not in get_settings().store.commerce.fulfillments:
        raise HTTPException(409, "تغییر تعداد فقط برای کالای فیزیکی فعال است")
    before = await stock_count(session, plan_id, warehouse_id)
    if expected_available is not None and before != expected_available:
        raise HTTPException(409, "موجودی تغییر کرده است. دوباره شمارش کنید")
    delta = quantity if kind in {"add", "return", "purchase"} else -quantity
    if kind == "correct":
        delta = quantity - before
    if abs(delta) > 50000:
        raise HTTPException(422, "حداکثر ۵۰ هزار واحد در هر تغییر مجاز است")
    if delta > 0:
        await inventory.add_items(
            session,
            plan_id,
            ({} for _ in range(delta)),
            warehouse_id=warehouse_id,
            unit_cost_irr=unit_cost_irr,
            log=False,
        )
        await _notify_restock(session, plan, delta)
    elif delta < 0:
        if before < -delta:
            raise HTTPException(409, "موجودی آزاد کافی نیست")
        selected = (
            select(Item.id)
            .where(Item.plan_id == plan_id, Item.warehouse_id == warehouse_id, Item.status == "available")
            .order_by(Item.created_at, Item.id)
            .limit(-delta)
            .with_for_update()
        )
        values = (
            {"warehouse_id": to_warehouse_id}
            if kind == "transfer"
            else {"status": {"damage": "damaged", "loss": "lost"}.get(kind, "removed")}
        )
        result = await session.execute(
            update(Item)
            .where(Item.id.in_(selected), Item.status == "available")
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != -delta:
            raise HTTPException(409, "موجودی تغییر کرده است")
    row = StockMovement(
        plan_id=plan_id,
        kind=kind,
        quantity=quantity,
        delta=delta,
        warehouse_id=warehouse_id,
        to_warehouse_id=to_warehouse_id,
        before_count=before,
        actor_id=actor_id,
        reason=reason.strip(),
        supplier=supplier,
        receipt=receipt,
        unit_cost_irr=unit_cost_irr,
    )
    session.add(row)
    audit.log(
        session,
        actor_id,
        "stock_" + kind,
        entity="plan",
        entity_id=plan_id,
        meta={"warehouse": warehouse_id, "delta": delta, "to": to_warehouse_id},
    )
    await session.flush()
    return row


async def balance(session, q, page, warehouse_id, low, default):
    await require_depot(session, warehouse_id)
    statuses = ("available", "reserved", "sold", "damaged", "lost")
    available = Item.status == "available"
    # Sum known receipt prices exactly. Fallback units use the current plan estimate.
    stats = (
        select(
            Item.plan_id,
            *(func.count().filter(Item.status == key).label(key) for key in statuses),
            func.count().filter(available, Item.unit_cost_irr.is_(None)).label("estimated"),
            report_sum(session, case((available, func.coalesce(Item.unit_cost_irr, 0)), else_=0)).label(
                "value"
            ),
        )
        .where(Item.warehouse_id == warehouse_id)
        .group_by(Item.plan_id)
        .subquery()
    )
    threshold = func.coalesce(Plan.low_stock_threshold, default)
    statement = (
        select(
            Plan,
            Product.name,
            *(stats.c[key] for key in statuses),
            stats.c.estimated,
            stats.c.value,
            threshold,
        )
        .join(Product)
        .outerjoin(stats, Plan.id == stats.c.plan_id)
        .where(
            Plan.fulfillment.in_(get_settings().store.commerce.fulfillments), Plan.fulfillment != "download"
        )
    )
    if warehouse_id != "main":
        statement = statement.where(Plan.fulfillment == "physical")
    if low:
        statement = statement.where(func.coalesce(stats.c.available, 0) <= threshold)
    if q:
        statement = statement.where(
            or_(
                Plan.id == q,
                Plan.barcode == q,
                Plan.sku.icontains(q, autoescape=True),
                Plan.name.icontains(q, autoescape=True),
                Product.name.icontains(q, autoescape=True),
            )
        )
    rows = (
        await session.execute(
            statement.order_by(Product.name, Plan.name, Plan.id).offset(20 * (page - 1)).limit(21)
        )
    ).all()
    result = []
    for plan, product, *counts, estimated, value, limit in rows[:20]:
        totals = {key: n or 0 for key, n in zip(statuses, counts, strict=True)}
        estimated = estimated or 0
        result.append(
            dict(
                id=plan.id,
                product=product,
                name=plan.name,
                sku=plan.sku or plan.id,
                barcode=plan.barcode,
                fulfillment=plan.fulfillment,
                threshold=limit,
                override=plan.low_stock_threshold,
                **totals,
                low=totals["available"] <= limit,
                estimated=estimated if plan.cost_irr is not None else 0,
                unknown=estimated if plan.cost_irr is None else 0,
                value_irr=report_amount(int(value or 0) + estimated * (plan.cost_irr or 0)),
            )
        )
    return {"items": result, "more": len(rows) > 20}
