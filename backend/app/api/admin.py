from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime, timedelta

import pyotp
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.orders import serialize_order
from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import require_permissions
from app.core.money import report_amount, report_sum
from app.models import (
    AuthToken,
    InventoryItem,
    Order,
    OrderLine,
    Payment,
    Plan,
    Product,
    ReplacementRequest,
    Shipment,
    StockAlert,
    User,
)
from app.schemas.schemas import (
    AdminStatsOut,
    InventoryBulkIn,
    InventoryItemOut,
    OrderOut,
    PlanIn,
    ProductIn,
    ProductOut,
    ReplacementOut,
    UserOut,
    UserStatusIn,
)
from app.services import audit, catalog, license_stock, merchandising, notifications
from app.services import inventory as inventory_service
from app.services.courses import published_plan
from app.services.preferences import enabled_module

PAID_LINES = ("delivered", "processing", "shipped", "return_requested", "return_approved", "return_declined", "returned", "replacement_shipped", "replaced")

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/stats", response_model=AdminStatsOut,
            dependencies=[Depends(require_permissions("analytics")), Depends(enabled_module("analytics"))])
async def stats(session: AsyncSession = Depends(get_session)) -> AdminStatsOut:
    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    revenue = await session.scalar(
        select(report_sum(session, OrderLine.amount_irr)).where(OrderLine.status.in_(PAID_LINES))
    )
    orders_total = await session.scalar(select(func.count()).select_from(Order))
    orders_today = await session.scalar(select(func.count()).select_from(Order).where(Order.created_at >= today_start))
    orders_paid = await session.scalar(select(func.count()).select_from(Order).where(
        Order.lines.any(OrderLine.status.in_(PAID_LINES))
    ))
    users_total = await session.scalar(select(func.count()).select_from(User).where(
        User.id.not_in(select(Order.user_id).join(Shipment).where(Shipment.guest_digest.is_not(None)))
    ))
    stock_available = await session.scalar(
        select(func.count()).select_from(InventoryItem).where(InventoryItem.status == "available")
    )
    pending_replacements = await session.scalar(
        select(func.count()).select_from(ReplacementRequest).where(ReplacementRequest.status == "pending")
    )

    # Group both series once. Count each paid order once even in a multi-line cart.
    since = today_start - timedelta(days=6)
    until = today_start + timedelta(days=1)
    paid_time = Order.paid_at
    if session.get_bind().dialect.name == "postgresql":
        paid_time = func.timezone("UTC", paid_time)
    day = func.date(paid_time)
    paid = (Order.paid_at >= since, Order.paid_at < until)
    counts = {
        str(date): count for date, count in await session.execute(
            select(day, func.count()).select_from(Order).where(*paid).group_by(day)
        )
    }
    sales = {
        str(date): int(value) for date, value in await session.execute(
            select(day, report_sum(session, OrderLine.amount_irr))
            .select_from(OrderLine).join(Order)
            .where(*paid, OrderLine.status.in_(PAID_LINES)).group_by(day)
        )
    }
    by_day = []
    for offset in range(7):
        date_key = (since + timedelta(days=offset)).date().isoformat()
        by_day.append({
            "date": date_key,
            "revenue_irr": report_amount(sales.get(date_key, 0)),
            "orders": counts.get(date_key, 0),
        })

    return AdminStatsOut(
        revenue_irr=report_amount(int(revenue)),
        revenue_today_irr=by_day[-1]["revenue_irr"],
        orders_total=int(orders_total or 0),
        orders_today=int(orders_today or 0),
        orders_paid=int(orders_paid or 0),
        users_total=int(users_total or 0),
        stock_available=int(stock_available or 0),
        pending_replacements=int(pending_replacements or 0),
        revenue_by_day=by_day,
    )


@router.get("/products", response_model=list[ProductOut], dependencies=[Depends(require_permissions("catalog"))])
async def all_products(session: AsyncSession = Depends(get_session), q: str = Query("",max_length=120),
                       state: str = Query("",pattern="^(draft|published|scheduled|archived)?$"),
                       limit: int | None = Query(50, ge=1, le=100), offset: int = Query(0,ge=0,le=10000000)) -> list[ProductOut]:
    stmt = select(Product).options(selectinload(Product.plans)).order_by(Product.sort_order, Product.name,Product.id)
    if q:
        stmt = stmt.where(or_(Product.name.icontains(q,autoescape=True),Product.slug.icontains(q,autoescape=True),
                              Product.id==q, Product.plans.any(or_(Plan.sku.icontains(q,autoescape=True), Plan.barcode==q))))
    if state:
        stmt = stmt.where({
            "published": Product.is_active,
            "scheduled": Product.publish_at.is_not(None),
            "archived": Product.archived,
            "draft": ~Product.is_active & ~Product.archived & Product.publish_at.is_(None)
        }[state])
    stmt = stmt.limit(limit).offset(offset)
    return await catalog.serialize_products(session, list(await session.scalars(stmt)), include_inactive=True)


@router.post("/products", status_code=status.HTTP_201_CREATED)
async def create_product(
    payload: ProductIn,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("catalog")),
) -> dict:
    from app.services.storefront_urls import reserve_new_slug

    await reserve_new_slug(session, "products", payload.slug)
    existing = await session.scalar(select(Product).where(Product.slug == payload.slug))
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="این اسلاگ قبلاً ثبت شده است")
    product = Product(**payload.model_dump())
    created_brand = await catalog.link_brand(session,product)
    session.add(product)
    await session.flush()
    audit.log(session, admin.id, "product_create", entity="product", entity_id=product.id, meta={"slug": product.slug})
    await session.commit()
    if created_brand:
        await merchandising.invalidate()
    return {"id": product.id, "slug": product.slug}


@router.put("/products/{product_id}")
async def update_product(
    product_id: str,
    payload: ProductIn,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("catalog")),
) -> dict:
    from app.services.storefront_urls import namespace_lock

    await namespace_lock(session)
    product = await session.get(Product, product_id, with_for_update=True)
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="محصول پیدا نشد")
    if await session.scalar(select(Product.id).where(Product.slug == payload.slug, Product.id != product.id)):
        raise HTTPException(status_code=409, detail="این اسلاگ قبلاً ثبت شده است")
    if product.slug != payload.slug:
        raise HTTPException(409, "نشانی محصول ثابت است")
    if product.archived and payload.is_active:
        raise HTTPException(409, "ابتدا محصول را از بایگانی خارج کنید")
    if payload.is_active:
        # Legacy clients restore the product page before its plans. Inactive
        # plans are excluded from public offers and blocked at checkout.
        if not product.is_active and not await session.scalar(
            select(Plan.id).where(
                Plan.product_id == product.id,
                Plan.fulfillment.in_(catalog.visible_fulfillments()),
            ).limit(1)
        ):
            raise HTTPException(422, "ابتدا یک تنوع با روش تحویل مجاز ثبت کنید.")
        product.publish_at = None
    old_brand = product.brand
    for key, value in payload.model_dump().items():
        if key in {"seo_title", "seo_description"} and key not in payload.model_fields_set:
            continue
        if key != "brand" or get_settings().store.commerce.brands:
            setattr(product, key, value)
    created_brand = old_brand != product.brand and await catalog.link_brand(session,product)
    audit.log(session, admin.id, "product_update", entity="product", entity_id=product.id, meta={"slug": product.slug})
    await session.commit()
    if created_brand:
        await merchandising.invalidate()
    return {"id": product.id}


def _check_price(payload: PlanIn) -> None:
    if payload.fulfillment not in get_settings().store.commerce.fulfillments:
        raise HTTPException(422, "Disabled fulfillment")
    if get_settings().store.currency == "USDT" and payload.price_usdt <= 0:
        raise HTTPException(422, "A positive USDT price is required")


@router.post("/plans", status_code=status.HTTP_201_CREATED)
async def create_plan(
    payload: PlanIn,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("catalog")),
) -> dict:
    product = await session.get(Product, payload.product_id)
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="محصول پیدا نشد")
    _check_price(payload)
    plan = Plan(**payload.model_dump())
    if not plan.sku:
        from app.models.models import new_id

        plan.id = plan.sku = new_id()
    session.add(plan)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "SKU already in use") from exc
    audit.log(session, admin.id, "plan_create", entity="plan", entity_id=plan.id, meta={"product_id": product.id})
    await session.commit()
    return {"id": plan.id}


@router.put("/plans/{plan_id}")
async def update_plan(
    plan_id: str,
    payload: PlanIn,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("catalog")),
) -> dict:
    plan = await session.get(Plan, plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="پلن پیدا نشد")
    _check_price(payload)
    if payload.fulfillment != plan.fulfillment:
        raise HTTPException(409, "Create a new variant to change fulfillment")
    payload.sku = payload.sku or plan.sku
    if plan.product_id != payload.product_id:
        raise HTTPException(status_code=400, detail="تغییر محصول پلن امکان‌پذیر نیست")
    for key, value in payload.model_dump().items():
        setattr(plan, key, value)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "SKU already in use") from exc
    audit.log(session, admin.id, "plan_update", entity="plan", entity_id=plan.id)
    await session.commit()
    return {"id": plan.id}


async def _notify_restock(session: AsyncSession, plan: Plan, added: int) -> None:
    if added > 0 and "stockAlerts" in get_settings().store.features and plan.fulfillment in catalog.visible_fulfillments():
        product = await session.scalar(select(Product).where(Product.id == plan.product_id).with_for_update())
        if not product or not product.is_active or not plan.is_active:
            return
        alerts = (
            await session.execute(
                select(StockAlert).with_for_update().where(
                    StockAlert.status == "pending",
                    or_(StockAlert.plan_id == plan.id, StockAlert.plan_id.is_(None)),
                    StockAlert.product_id == plan.product_id,
                )
            )
        ).scalars().all()
        now = datetime.now(UTC)
        for alert in alerts:
            notifications.enqueue(
                session,
                "back_in_stock",
                {"product_name": product.name if product else "", "slug": product.slug if product else ""},
                user_id=alert.user_id,
                telegram_id=alert.telegram_id,
                email=alert.email,
                phone=alert.phone,
            )
            alert.status = "notified"
            alert.notified_at = now


@router.post("/inventory", status_code=status.HTTP_201_CREATED)
async def add_inventory(
    payload: InventoryBulkIn,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("inventory")),
) -> dict:
    plan = await session.get(Plan, payload.plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="پلن پیدا نشد")
    try:
        if plan.fulfillment not in get_settings().store.commerce.fulfillments:
            raise HTTPException(409, "Fulfillment disabled")
        if payload.quantity is not None and plan.fulfillment != "physical":
            raise HTTPException(422, "A quantity can only be used for physical stock")
        rows = payload.items or ({} for _ in range(payload.quantity))
        added = await inventory_service.add_items(session, payload.plan_id, rows, actor_id=admin.id)
    except license_stock.DuplicateLicenseError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    audit.log(session, admin.id, "inventory_add", entity="plan", entity_id=plan.id, meta={"added": added})
    await _notify_restock(session, plan, added)
    await session.commit()
    return {"added": added}


class InventoryImportIn(BaseModel):
    plan_id: str
    format: str = "csv"  # csv | json
    content: str = Field(max_length=5_242_880)


@router.post("/inventory/import", status_code=status.HTTP_201_CREATED, dependencies=[Depends(enabled_module("imports"))])
async def import_inventory(
    payload: InventoryImportIn,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("inventory")),
) -> dict:
    plan = await session.get(Plan, payload.plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="پلن پیدا نشد")
    items: list[dict] = []
    errors: list[str] = []
    fmt = payload.format.lower().strip()
    if fmt == "json":
        try:
            raw = json.loads(payload.content)
            if not isinstance(raw, list):
                raise ValueError("JSON باید آرایه‌ای از آبجکت‌ها باشد")
            candidates = raw
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"JSON نامعتبر: {exc}") from None
    elif fmt == "csv":
        reader = csv.DictReader(io.StringIO(payload.content.strip()))
        candidates = list(reader)
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="فرمت باید csv یا json باشد")

    if plan.fulfillment not in get_settings().store.commerce.fulfillments:
        raise HTTPException(409, "Fulfillment disabled")
    if plan.fulfillment in {"download", "physical"}:
        raise HTTPException(400, "Use variant stock controls")
    if len(candidates) > 50_000:
        raise HTTPException(413, "Use batches of at most 50,000 rows")
    for idx, row in enumerate(candidates, start=1):
        if plan.fulfillment == "license":
            field = "gift_code" if isinstance(row, dict) and row.get("gift_code") else "license_key"
            key = row.get(field) if isinstance(row, dict) else None
            if (isinstance(key, str) and 0 < len(key.strip()) <= 1024
                    and not (field == "gift_code" and (
                        "digital" not in get_settings().store.commerce.industries or row.get("license_key")
                    ))):
                items.append({field: key.strip()})
            else:
                errors.append(f"Invalid license on row {idx}")
            continue
        if not isinstance(row, dict) or not str(row.get("email") or "").strip() or not str(row.get("password") or "").strip():
            errors.append(f"ردیف {idx}: ایمیل یا رمز عبور خالی است")
            continue
        if any(not isinstance(key, str) or isinstance(value, (list, dict)) for key, value in row.items()):
            errors.append(f"ردیف {idx}: قالب داده معتبر نیست")
            continue
        secret = str(row.get("totp_secret") or "").strip()
        if secret:
            try:
                pyotp.TOTP(secret).now()
            except Exception:  # noqa: BLE001
                errors.append(f"ردیف {idx}: کلید totp_secret نامعتبر است")
                continue
        items.append({k: str(v).strip() for k, v in row.items() if v is not None})

    try:
        added = await inventory_service.add_items(session, payload.plan_id, items, actor_id=admin.id) if items else 0
    except license_stock.DuplicateLicenseError as exc:
        raise HTTPException(409, str(exc)) from exc
    await _notify_restock(session, plan, added)
    audit.log(session, admin.id, "inventory_import", entity="plan", entity_id=plan.id, meta={"added": added, "errors": len(errors)})
    await session.commit()
    return {"added": added, "errors": errors}


@router.get("/analytics", dependencies=[Depends(require_permissions("analytics")), Depends(enabled_module("analytics"))])
async def admin_analytics(session: AsyncSession = Depends(get_session)) -> dict:
    total_orders = int(await session.scalar(select(func.count()).select_from(Order)) or 0)
    delivered_orders = int(
        await session.scalar(select(func.count()).select_from(Order).where(Order.status == "delivered")) or 0
    )
    total_revenue = int(
        await session.scalar(
            select(report_sum(session, OrderLine.amount_irr)).where(OrderLine.status.in_(PAID_LINES))
        )
        or 0
    )
    total_discounts = int(
        await session.scalar(
            select(report_sum(session, Order.discount_irr)).where(Order.status == "delivered")
        )
        or 0
    )
    conversion_rate = round((delivered_orders / total_orders) * 100, 1) if total_orders > 0 else 0.0

    top_rows = (
        await session.execute(
            select(OrderLine.plan_id, Plan.name, Product.name, func.count(OrderLine.id), report_sum(session, OrderLine.amount_irr))
            .join(Plan, Plan.id == OrderLine.plan_id)
            .join(Product, Product.id == Plan.product_id)
            .where(OrderLine.status.in_(PAID_LINES))
            .group_by(OrderLine.plan_id, Plan.name, Product.name)
            .order_by(func.count(OrderLine.id).desc())
            .limit(5)
        )
    ).all()
    top_plans = []
    for plan_id, plan_name, product_name, count, rev in top_rows:
        top_plans.append(
            {
                "plan_id": plan_id,
                "plan_name": plan_name,
                "product_name": product_name,
                "orders": int(count),
                "revenue_irr": report_amount(int(rev)),
            }
        )

    available = (
        select(InventoryItem.plan_id, func.count().label("qty"))
        .where(InventoryItem.status == "available")
        .group_by(InventoryItem.plan_id).subquery()
    )
    qty = func.coalesce(available.c.qty, 0)
    low_stock = (await session.execute(
        select(Plan.id.label("plan_id"), Plan.name.label("plan_name"),
               Product.name.label("product_name"), qty.label("stock"))
        .join(Product, Product.id == Plan.product_id)
        .outerjoin(available, available.c.plan_id == Plan.id)
        .where(Plan.is_active.is_(True), qty <= 2,
               Plan.fulfillment.in_(get_settings().store.commerce.fulfillments),
               or_(Plan.fulfillment != "download", Plan.asset_id.is_(None) & ~published_plan()))
        .order_by(qty, Plan.id)
    )).mappings().all()

    settlement_rows = (await session.execute(
        select(OrderLine.currency, OrderLine.status, report_sum(session, OrderLine.amount))
        .where(OrderLine.status.in_((*PAID_LINES, "refunded")))
        .group_by(OrderLine.currency, OrderLine.status)
    )).all()
    settlement = {}
    for currency, state, amount in settlement_rows:
        group = settlement.setdefault(currency, {"gross": 0, "refunded": 0, "net": 0})
        group["gross"] += int(amount)
        group["refunded" if state == "refunded" else "net"] += int(amount)
    return {
        "settlement_minor_units": {
            currency: {key: report_amount(value) for key, value in values.items()}
            for currency, values in settlement.items()
        },
        "total_orders": total_orders,
        "delivered_orders": delivered_orders,
        "conversion_rate": conversion_rate,
        "total_revenue_irr": report_amount(total_revenue),
        "total_discounts_irr": report_amount(total_discounts),
        "top_plans": top_plans,
        "low_stock": [dict(row) for row in low_stock],
    }


@router.get("/inventory", response_model=list[InventoryItemOut], dependencies=[Depends(require_permissions("inventory"))])
async def list_inventory(
    plan_id: str | None = Query(default=None),
    item_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> list[InventoryItemOut]:
    stmt = select(InventoryItem).order_by(InventoryItem.created_at.desc(), InventoryItem.id).offset(offset).limit(limit)
    if plan_id:
        stmt = stmt.where(InventoryItem.plan_id == plan_id)
    if item_status:
        stmt = stmt.where(InventoryItem.status == item_status)
    rows = (await session.execute(stmt)).scalars().all()
    return [InventoryItemOut.model_validate(item) for item in rows]


@router.get("/orders", response_model=list[OrderOut])
async def list_orders(
    order_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    q: str = Query(default="", max_length=255),
    session: AsyncSession = Depends(get_session),
    viewer: User = Depends(require_permissions("orders")),
) -> list[OrderOut]:
    stmt = (
        select(Order).options(selectinload(Order.plan).selectinload(Plan.product))
        .order_by(Order.created_at.desc(), Order.id).offset(offset).limit(limit)
    )
    if term := q.strip():
        stmt = stmt.where(or_(
            Order.id.startswith(term, autoescape=True),
            Order.user_id.in_(select(User.id).where(User.email == term.lower())),
            Order.id.in_(select(Payment.order_id).where(or_(Payment.id == term, Payment.settlement_id == term)))
            if "finance" in viewer.permissions else False,
        ))
    if order_status:
        stmt = stmt.where(Order.status == order_status)
    rows = (await session.execute(stmt)).scalars().all()
    results = [await serialize_order(session, order, preloaded=True) for order in rows]
    for order in results:
        if "finance" not in viewer.permissions:
            order.payments = []
        for payment in order.payments:
            payment.payment_url, payment.payload = None, {}
    return results


@router.get("/replacements", response_model=list[ReplacementOut], dependencies=[Depends(require_permissions("orders"))])
async def list_replacements(session: AsyncSession = Depends(get_session)) -> list[ReplacementOut]:
    rows = (
        await session.execute(select(ReplacementRequest).order_by(ReplacementRequest.created_at.desc()).limit(200))
    ).scalars().all()
    return [ReplacementOut.model_validate(r) for r in rows]


@router.post("/replacements/{request_id}/approve", response_model=ReplacementOut)
async def approve_replacement(
    request_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("orders")),
) -> ReplacementOut:
    request = await session.get(ReplacementRequest, request_id, with_for_update=True)
    if request is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="درخواست پیدا نشد")
    if request.status != "pending":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="این درخواست قبلاً بررسی شده است")
    order = await session.get(Order, request.order_id)
    if order is None or order.is_cart:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="سفارش پیدا نشد")
    if order.status != "delivered" or not order.paid_at:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="تنها سفارش پرداخت‌شده و تحویل‌شده قابل تعویض است")
    plan = await session.get(Plan, order.plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="پلن پیدا نشد")

    old_item = await session.get(InventoryItem, order.inventory_item_id) if order.inventory_item_id else None
    new_item = await inventory_service.reserve_item(session, plan.id, order.id, 60)
    if new_item is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="موجودی جایگزین برای این پلن وجود ندارد")
    now = datetime.now(UTC)
    if old_item is not None:
        old_item.status = "disabled"
    new_item.status = "sold"
    new_item.sold_at = now
    new_item.reserved_until = None
    new_item.warranty_until = now + timedelta(days=plan.duration_days)
    order.inventory_item_id = new_item.id
    order.expires_at = new_item.warranty_until
    for line in order.lines:
        line.inventory_item_id, line.expires_at = new_item.id, order.expires_at
    request.status = "approved"
    request.resolved_at = now
    audit.log(session, admin.id, "replacement_approve", entity="replacement", entity_id=request.id)
    await session.commit()
    return ReplacementOut.model_validate(request)


@router.post("/replacements/{request_id}/reject", response_model=ReplacementOut)
async def reject_replacement(
    request_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("orders")),
) -> ReplacementOut:
    request = await session.get(ReplacementRequest, request_id, with_for_update=True)
    if request is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="درخواست پیدا نشد")
    if request.status != "pending":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="این درخواست قبلاً بررسی شده است")
    request.status = "rejected"
    request.resolved_at = datetime.now(UTC)
    audit.log(session, admin.id, "replacement_reject", entity="replacement", entity_id=request.id)
    await session.commit()
    return ReplacementOut.model_validate(request)


@router.get("/users", response_model=list[UserOut], dependencies=[Depends(require_permissions("staff"))])
async def list_users(
    limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0),
    q: str = Query(default="", max_length=255), session: AsyncSession = Depends(get_session),
) -> list[UserOut]:
    guests = select(Order.user_id).join(Shipment).where(Shipment.guest_digest.is_not(None))
    stmt = select(User).where(User.id.not_in(guests)).order_by(User.created_at.desc(), User.id).offset(offset).limit(limit)
    if term := q.strip():
        stmt = stmt.where(or_(*(
            column.icontains(term, autoescape=True) for column in
            (User.email, User.first_name, User.telegram_username, User.referral_code, User.phone, User.id)
        )))
    rows = list(await session.scalars(stmt))
    user_ids = [user.id for user in rows]
    stats: dict[str, tuple[int, int | str]] = {}
    if user_ids:
        order_rows = (
            await session.execute(
                select(
                    Order.user_id, func.count(func.distinct(Order.id)),
                    report_sum(session, case((OrderLine.status.in_(PAID_LINES), OrderLine.amount_irr), else_=0)),
                )
                .outerjoin(OrderLine, OrderLine.order_id == Order.id)
                .where(Order.user_id.in_(user_ids))
                .group_by(Order.user_id)
            )
        ).all()
        stats = {user_id: (int(count or 0), report_amount(int(total))) for user_id, count, total in order_rows}
    result: list[UserOut] = []
    for user in rows:
        out = UserOut.model_validate(user)
        out.orders_count, out.total_spent_irr = stats.get(user.id, (0, 0))
        result.append(out)
    return result


@router.patch("/users/{user_id}/status", response_model=UserOut)
async def update_user_status(
    user_id: str,
    payload: UserStatusIn,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("customers", "customer_status")),
) -> UserOut:
    user = await session.get(User, user_id, with_for_update=True)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="کاربر پیدا نشد")
    if await session.scalar(select(Order.id).join(Shipment).where(
        Order.user_id == user.id, Shipment.guest_digest.is_not(None)
    )):
        raise HTTPException(404, "Guest orders have no login")
    if user.id == admin.id and not payload.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="نمی‌توانید حساب خودتان را مسدود کنید")
    if user.is_admin or get_settings().is_support_staff(user.id):
        raise HTTPException(403, "تغییر وضعیت همکار از پرونده مشتری مجاز نیست")
    if payload.is_active and not user.is_active:
        # Keep suspended accounts blocked with 403, then require a fresh login on recovery.
        user.session_version += 1
    user.is_active = payload.is_active
    if not payload.is_active:
        await session.execute(
            update(AuthToken)
            .where(AuthToken.user_id == user.id, AuthToken.kind == "refresh", AuthToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
    audit.log(
        session,
        admin.id,
        "user_ban" if not payload.is_active else "user_unban",
        entity="user",
        entity_id=user.id,
    )
    await session.commit()
    return UserOut.model_validate(user)
