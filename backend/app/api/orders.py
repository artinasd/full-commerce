from __future__ import annotations

import hmac
from datetime import UTC, datetime
from html import escape
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, EmailStr
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.cache import cache
from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import get_current_user, permissions_for
from app.core.jalali import format_iran_address, format_jalali, format_toman_fa
from app.models import Order, OrderLine, Payment, Plan, Product, User
from app.schemas.schemas import (
    CredentialsOut,
    OrderCreatedOut,
    OrderCreateIn,
    OrderOut,
    OtpOut,
    PaymentMethod,
    PurchaseIn,
)
from app.services import checkout, shipping, vault
from app.services import orders as orders_service
from app.services import otp as otp_service
from app.services import payments as payments_service
from app.services.preferences import preferences

router = APIRouter(prefix="/orders", tags=["orders"])


async def serialize_order(session: AsyncSession, order: Order, *, preloaded: bool = False) -> OrderOut:
    plan = await session.get(Plan, order.plan_id)
    product = await session.get(Product, plan.product_id) if plan else None
    payment_rows = sorted(order.payments, key=lambda p: p.created_at) if preloaded else (
        await session.execute(select(Payment).where(Payment.order_id == order.id).order_by(Payment.created_at))
    ).scalars().all()
    return OrderOut(
        id=order.id,
        lines=order.lines,
        shipment=shipping.public_details(order.shipment),
        is_cart=order.is_cart,
        status=order.status,
        payment_method=order.payment_method,
        currency=order.currency,
        amount_irr=order.amount_irr,
        amount_usdt=order.amount_usdt,
        discount_irr=order.discount_irr,
        promo_code=order.promo_code,
        customer_note=(vault.decrypt_item(order.encrypted_customer_note)["note"] if order.encrypted_customer_note else None),
        auto_renew=order.auto_renew,
        plan_id=order.plan_id,
        created_at=order.created_at,
        paid_at=order.paid_at,
        delivered_at=order.delivered_at,
        expires_at=order.expires_at,
        renewal_of_order_id=order.renewal_of_order_id,
        product_name=order.product_label or (product.name if product else ""),
        product_slug=product.slug if product else "",
        plan_name=order.plan_label or (plan.name if plan else ""),
        duration_days=0 if order.is_cart else order.duration_days or (plan.duration_days if plan else 0),
        payment_deadline=orders_service.payment_deadline(order),
        renewal_quote=(
            checkout.quote(plan)
            if not order.is_cart and plan and product and product.is_active and order.status == "delivered"
            and "renewals" in get_settings().store.features and "account" in get_settings().store.commerce.fulfillments else None
        ),
        payments=[checkout.payment_view(p, orders_service.payment_deadline(order)) for p in payment_rows],
    )


@router.post("", response_model=OrderCreatedOut, status_code=status.HTTP_201_CREATED)
async def create_order(
    payload: OrderCreateIn,
    idempotency_key: str | None = Header(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> OrderCreatedOut:
    payment_id, prior = await checkout.claim(session, user.id, "order", payload, idempotency_key)
    if prior:
        order = await session.get(Order, prior.order_id)
        return OrderCreatedOut(order=await serialize_order(session, order), payment=checkout.payment_view(prior, orders_service.payment_deadline(order)))
    plan = await session.get(Plan, payload.plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="پلن پیدا نشد")
    try:
        order, payment = await orders_service.create_order(
            session,
            user,
            plan,
            payload.payment_method,
            renewal_of_order_id=payload.renewal_of_order_id,
            promo_code=payload.promo_code,
            payment_id=payment_id,
            expected_amount=payload.expected_amount,
            expected_duration_days=payload.expected_duration_days,
        )
    except orders_service.OutOfStock:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="موجودی این پلن تمام شده است") from None
    except orders_service.OrderError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    except payments_service.PaymentError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from None
    return OrderCreatedOut(
        order=await serialize_order(session, order),
        payment=checkout.payment_view(payment, orders_service.payment_deadline(order)) if payment else None,
    )


class AutoRenewIn(BaseModel):
    enabled: bool


@router.patch("/{order_id}/auto-renew", response_model=OrderOut)
async def toggle_auto_renew(
    order_id: str,
    payload: AutoRenewIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> OrderOut:
    try:
        order = await orders_service.get_owned_order(session, user, order_id)
    except orders_service.OrderError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    if order.is_cart or order.renewal_of_order_id or order.status != "delivered":
        raise HTTPException(400, "تمدید خودکار فقط برای سفارش اصلی تحویل‌شده فعال می‌شود")
    order.auto_renew = payload.enabled
    await session.commit()
    return await serialize_order(session, order)


class OrderLookupIn(BaseModel):
    order_id: str
    email: EmailStr


@router.post("/lookup")
async def guest_order_lookup(
    payload: OrderLookupIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    client_ip = request.client.host if request.client else "unknown"
    order_key = payload.order_id.strip()
    attempts = await cache.incr(f"orders:lookup:{client_ip}", ttl=60)
    order_attempts = await cache.incr(f"orders:lookup_id:{order_key}", ttl=300)
    if attempts > 10 or order_attempts > 15:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="تعداد درخواست‌های پیگیری زیاد است؛ کمی صبر کنید",
        )
    order = await session.get(Order, order_key)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="سفارش پیدا نشد")
    owner = await session.get(User, order.user_id)
    if owner is None or not hmac.compare_digest((owner.email or "").lower(), str(payload.email).lower().strip()):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="سفارش پیدا نشد")
    plan = await session.get(Plan, order.plan_id)
    product = await session.get(Product, plan.product_id) if plan else None
    return {
        "id": order.id,
        "status": order.status,
        "product_name": order.product_label or (product.name if product else ""),
        "plan_name": order.plan_label or (plan.name if plan else ""),
        "amount_irr": order.amount_irr,
        "discount_irr": order.discount_irr,
        "created_at": order.created_at,
        "expires_at": order.expires_at,
    }


def _variant_details(line: OrderLine) -> str:
    parts = [line.sku, line.barcode, *(f"{name}: {value}" for name, value in (line.options or {}).items())]
    return " · ".join(f"<bdi>{escape(value)}</bdi>" for value in parts if value)


INVOICE_STATES = {
    "pending_payment": "در انتظار پرداخت", "paid": "پرداخت‌شده", "processing": "در حال آماده‌سازی",
    "delivered": "تحویل‌شده", "partially_shipped": "ارسال بخشی از سفارش", "shipped": "ارسال‌شده",
    "payment_review": "در انتظار بررسی پرداخت", "cancelled": "لغو شده", "expired": "منقضی شده",
    "return_requested": "درخواست مرجوعی", "return_pending": "در حال مرجوعی", "returned": "مرجوع شده",
    "return_approved": "تأیید مرجوعی", "return_declined": "رد مرجوعی", "refunded": "بازپرداخت شده",
    "partially_refunded": "بازپرداخت بخشی از سفارش", "replacement_shipped": "ارسال جایگزین",
    "replaced": "تعویض شده", "failed": "ناموفق", "cod_pending": "در انتظار تسویه در محل",
}


@router.get("/{order_id}/invoice", response_class=HTMLResponse)
async def order_invoice(
    order_id: str,
    packing: bool = False,
    tracking: str | None = Query(None, max_length=100),
    user: User = Depends(shipping.order_user),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    order = await session.get(Order, order_id)
    if order is None or ((packing or order.user_id != user.id) and "orders" not in permissions_for(user)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="سفارش پیدا نشد")
    prefs = await preferences(session)
    store = get_settings().store
    issued = orders_service._as_utc(order.created_at).astimezone(ZoneInfo(store.timezone))

    def display_status(code):
        return escape(code.replace("_", " ").title() if store.english else INVOICE_STATES.get(code, code))

    identity = " · ".join(escape(s) for s in (
        prefs.legal_name, prefs.tax_id, prefs.phone, prefs.contact, prefs.address
    ) if s)
    issued_label = (
        f"{issued:%Y-%m-%d %H:%M %z}"
        if store.english
        else format_jalali(order.created_at, store.timezone, include_time=True, month_name=True)
    )
    brand = (
        f'<img src="{escape(prefs.logo)}" alt="" width="55" height="55">'
        f"<p>{identity}</p><small>{escape(issued_label)}</small>"
    )
    footer = f"<footer>{escape(prefs.invoice_footer)}</footer>"
    print_control = (f"<style>@media print{{button{{display:none}}tr{{break-inside:avoid}}}}</style>"
                     f"<button onclick='window.print()'>{'Print' if get_settings().store.english else 'چاپ / ذخیره PDF'}</button>")
    if packing:
        if not order.shipment or (not order.paid_at and order.payment_method != "cod"):
            raise HTTPException(409, "مرسوله پرداخت‌شده پیدا نشد")
        address = shipping.public_details(order.shipment)["address"]
        recipient = (
            " · ".join(escape(address.get(key, "")) for key in ("name", "phone", "region", "city", "street", "postal") if address.get(key))
            if store.english
            else f"{escape(address.get('name', ''))} · {escape(address.get('phone', ''))} · {escape(format_iran_address(address))}"
        )
        parcels = []
        for line in order.lines:
            if line.fulfillment != "physical" or line.status not in {"processing","shipped","replacement_shipped"}:
                continue
            item = line.replacement or {}
            code = item.get("tracking") or line.tracking or ""
            if tracking is not None and tracking != code:
                continue
            details = escape(item["sku"]) if item else _variant_details(line)
            parcels.append(f"<tr><td>□ {escape(item.get('product') or line.product_name or '')}"
                           f" · {escape(item.get('name') or line.plan_name or '')}</td>"
                           f"<td>{details}</td><td>{escape(item.get('carrier') or line.carrier or '')} {escape(code)}</td></tr>")
        if not parcels:
            raise HTTPException(409,"مرسوله بازی وجود ندارد")
        return HTMLResponse(
            '<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8"><title>برگه بسته‌بندی</title>'
            '<style>body{font:16px/2 Tahoma;margin:5%}table{width:100%}td{padding:10px;border-bottom:1px solid #ccc}</style>'
            f"<h1>برگه بسته‌بندی · {escape(prefs.name)}</h1>{brand}<p>{escape(order.id)}</p>"
            f"<h2>گیرنده</h2><p>{recipient}</p><table><tr><th>کالا</th><th>شناسه</th><th>حمل و رهگیری</th></tr>"
            f"<tbody>{''.join(parcels)}</tbody></table>{print_control}</html>",
            headers={"Cache-Control":"private, no-store"})
    owner = await session.get(User, order.user_id)
    plan = await session.get(Plan, order.plan_id)
    product = await session.get(Product, plan.product_id) if plan else None
    product_name = escape(order.product_label or (product.name if product else get_settings().store.name))
    plan_name = escape(order.plan_label or (plan.name if plan else ""))
    total = f"{order.amount_usdt:.2f} USDT" if order.currency == "USDT" else f"{order.amount_irr:,} ریال"
    customer = escape((owner.first_name or owner.email or owner.id) if owner else "")
    if order.is_cart:
        if order.shipment:
            customer = escape(shipping.public_details(order.shipment)["address"]["name"])
        def money(value):
            if order.currency == "USDT":
                return f"{value // 100}.{value % 100:02d} USDT"
            return f"{value:,} {'IRR' if store.english else 'ریال'}"

        rows = "".join(
            f"<tr><td>{escape(line.product_name or '')} · {escape(line.plan_name or '')}</td>"
            f"<td>{_variant_details(line)}</td><td>{display_status(line.status)}</td><td>{money(line.amount)}</td></tr>"
            for line in order.lines
        )
        gross = sum(line.amount for line in order.lines)
        tax, freight = sum(row.tax for row in order.lines), sum(row.freight for row in order.lines)
        cod_fee = sum(row.cod_fee or 0 for row in order.lines)
        breakdown = ""
        if order.shipment:
            sub, ship, vat = ("Subtotal", "Shipping", "Tax") if store.english else ("جمع کالا", "ارسال", "مالیات")
            cod_part = (
                f" · {'COD Fee' if store.english else 'کارمزد پرداخت در محل'} {money(cod_fee)}"
                if cod_fee > 0
                else ""
            )
            breakdown = (
                f"<p>{sub} {money(gross - tax - freight - cod_fee)} · {ship} {money(freight)}"
                f" · {vat} {money(tax)}{cod_part}</p>"
            )
            if not store.english:
                addr_obj = shipping.public_details(order.shipment)["address"]
                breakdown += f"<p>نشانی تحویل: {escape(format_iran_address(addr_obj))}</p>"
                if order.shipment.shipping_method_name:
                    breakdown += f"<p>روش ارسال: {escape(order.shipment.shipping_method_name)}</p>"
                breakdown += f"<p>جمع به تومان: {escape(format_toman_fa(gross))}</p>"
        if order.discount_irr:
            label = "Item discounts" if store.english else "تخفیف کالا"
            breakdown += f"<p>{label} {money(order.discount_irr)}</p>"
        refunds = sum(
            line.refunded_amount or (0 if line.campaign_discount_irr else line.amount)
            for line in order.lines if line.refunded_at
        )
        columns = (
            ("Item", "Variant", "Status", "Total") if store.english
            else ("کالا و مدل", "مشخصات و شناسه", "وضعیت", "مبلغ ردیف")
        )
        header = "".join(f"<th>{label}</th>" for label in columns)
        heading, refunded, net = ("Invoice", "Refunds", "Net") if store.english else ("فاکتور", "بازپرداخت", "خالص")
        return HTMLResponse(
            f'<!doctype html><html lang="{store.locale}" dir="{store.direction}"><meta charset="utf-8">'
            f"<title>{heading} · {escape(prefs.name)}</title>"
            "<style>body{font:16px/1.6 system-ui;max-width:820px;margin:6% auto;padding:24px}"
            f"h1{{color:{prefs.accent}}}"
            "body{overflow-wrap:anywhere;color:#192838}h2{font-size:1.1em}img{object-fit:contain}"
            "table{width:100%;border-collapse:collapse}thead{background:#edf2f7}"
            "th,td{text-align:start;padding:8px;border-bottom:1px solid #d5dee6}"
            "footer{margin:2em 0;white-space:pre-line}button{font:inherit;padding:5px 16px}"
            "@media(max-width:540px){body{font-size:13px;padding:8px}th,td{padding:4px}}</style>"
            f"<h1>{escape(prefs.name)}</h1>{brand}<h2>{heading} {escape(order.id)}</h2>"
            f"<p>{customer} · {display_status(order.status)}</p><table><thead><tr>{header}</tr></thead><tbody>{rows}</tbody></table>{breakdown}<p>{money(gross)}</p>"
            f"<p>{refunded} {money(refunds)}</p><b>{net} {money(gross-refunds)}</b>{footer}{print_control}</html>",
            headers={"Cache-Control": "private, no-store"},
        )
    if order.lines:
        plan_name += f"<br><small>{_variant_details(order.lines[0])}</small>"
    if not store.classic:
        en = store.english
        heading = "Invoice" if en else "فاکتور"
        duration = order.duration_days or (plan.duration_days if plan else 0)
        if en and order.currency == "IRR":
            total = f"{order.amount_irr:,} IRR"
        return HTMLResponse(
            f'<!doctype html><html lang="{store.locale}" dir="{store.direction}"><meta charset="utf-8">'
            f"<title>{heading} · {escape(prefs.name)}</title>"
            f"<style>body{{font:18px/1.6 system-ui;max-width:680px;margin:6% auto;padding:24px}}"
            f"h1{{color:{prefs.accent}}}@media print{{button{{display:none}}}}</style>"
            f"<h1>{escape(prefs.name)}</h1>{brand}<h2>{heading} {escape(order.id)}</h2>"
            f"<p>{customer}</p><p>{product_name} · {plan_name} · {duration} {'days' if en else 'روز'}</p>"
            f"<p>{display_status(order.status)} · <b>{total}</b></p>{footer}"
            f"<button onclick='window.print()'>{'Print' if en else 'چاپ'}</button></html>",
            headers={"Cache-Control": "private, no-store"},
        )
    html = (
        '<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8">'
        f"<title>فاکتور سفارش {escape(order.id[:8])}</title>"
        "<style>body{font-family:Tahoma,'Vazirmatn',sans-serif;background:#f4f6fa;margin:0;padding:32px;color:#0b1526}"
        ".card{max-width:720px;margin:0 auto;background:#fff;border-radius:16px;padding:32px;border:1px solid #e2e8f0}"
        "table{width:100%;border-collapse:collapse;margin-top:20px}th,td{padding:12px;border-bottom:1px solid #e2e8f0;text-align:right}"
        ".print{margin-top:24px;padding:10px 20px;background:#0284c7;color:#fff;border:0;border-radius:8px;cursor:pointer}"
        "@media print{.print{display:none}}</style></head><body><div class='card'>"
        f"<h1>فاکتور فروش {escape(prefs.name)}</h1>{brand}"
        f"<p>شماره سفارش: <code>{escape(order.id)}</code></p>"
        f"<p>مشتری: {customer}</p>"
        f"<p>وضعیت: {display_status(order.status)}</p>"
        f"<p>مدت اشتراک: {order.duration_days or (plan.duration_days if plan else 0)} روز</p>"
        "<table><thead><tr><th>شرح</th><th>تخفیف (ریال)</th><th>مبلغ نهایی</th></tr></thead>"
        f"<tbody><tr><td>{product_name} — {plan_name}</td><td>{order.discount_irr:,}</td>"
        f"<td><strong>{total}</strong></td></tr></tbody></table>"
        "<button class='print' onclick='window.print()'>چاپ / ذخیره PDF</button>"
        f"{footer}</div></body></html>"
    )
    return HTMLResponse(content=html, headers={"Cache-Control": "private, no-store"})


@router.get("", response_model=list[OrderOut])
async def my_orders(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
    limit: int = Query(default=100, ge=1, le=200), offset: int = Query(default=0, ge=0),
) -> list[OrderOut]:
    stmt = (
        select(Order).where(Order.user_id == user.id)
        .options(selectinload(Order.plan).selectinload(Plan.product))
        .order_by(Order.created_at.desc(), Order.id).offset(offset).limit(limit)
    )
    rows = list(await session.scalars(stmt))
    return [await serialize_order(session, order, preloaded=True) for order in rows]


@router.get("/summary")
async def order_summary(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
) -> dict:
    active = and_(
        Order.status == "delivered", Order.renewal_of_order_id.is_(None), Order.expires_at > datetime.now(UTC)
    )
    owned = Order.user_id == user.id
    counts = select(func.count(Order.id), func.count(Order.id).filter(active)).where(owned)
    total, subscriptions = (await session.execute(counts)).one()
    stmt = select(Order).options(selectinload(Order.plan).selectinload(Plan.product)).where(owned)
    recent = list(await session.scalars(stmt.order_by(Order.created_at.desc(), Order.id).limit(6)))
    upcoming = list(await session.scalars(stmt.where(active).order_by(Order.expires_at, Order.id).limit(4)))
    return {
        "total": total,
        "subscriptions": subscriptions,
        "recent": [await serialize_order(session, order, preloaded=True) for order in recent],
        "active": [await serialize_order(session, order, preloaded=True) for order in upcoming],
    }


@router.get("/{order_id}", response_model=OrderOut)
async def get_order(
    order_id: str, user: User = Depends(shipping.order_user), session: AsyncSession = Depends(get_session)
) -> OrderOut:
    try:
        order = await orders_service.get_owned_order(session, user, order_id)
    except orders_service.OrderError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    return await serialize_order(session, order)


@router.post("/{order_id}/cancel", response_model=OrderOut)
async def cancel_order(
    order_id: str, user: User = Depends(shipping.order_user), session: AsyncSession = Depends(get_session)
) -> OrderOut:
    try:
        order = await orders_service.cancel_order(session, user, order_id)
    except orders_service.OrderError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    return await serialize_order(session, order)


@router.get("/{order_id}/credentials", response_model=CredentialsOut)
async def order_credentials(
    order_id: str, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> CredentialsOut:
    try:
        data = await orders_service.get_credentials(session, user, order_id)
    except orders_service.OrderError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    return CredentialsOut(**data)


@router.get("/{order_id}/otp", response_model=OtpOut)
async def order_otp(
    order_id: str, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> OtpOut:
    attempts = await cache.incr(f"otp:rate:{user.id}:{order_id}", ttl=60)
    if attempts > 10:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="تعداد درخواست‌های کد ورود زیاد است؛ کمی صبر کنید",
        )
    try:
        data = await otp_service.get_order_otp(session, user, order_id)
    except (orders_service.OrderError, otp_service.OtpError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    return OtpOut(**data)


class RenewIn(PurchaseIn):
    payment_method: PaymentMethod = "wallet"


@router.post("/{order_id}/renew", response_model=OrderCreatedOut, status_code=status.HTTP_201_CREATED)
async def renew_order(
    order_id: str,
    payload: RenewIn,
    idempotency_key: str | None = Header(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> OrderCreatedOut:
    try:
        original = await orders_service.get_owned_order(session, user, order_id)
    except orders_service.OrderError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    request = OrderCreateIn(plan_id=original.plan_id, renewal_of_order_id=order_id, **payload.model_dump())
    return await create_order(request, idempotency_key, user, session)
