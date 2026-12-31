"""Checkout, after-sales operations and private digital delivery."""

import base64
import binascii
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin import _notify_restock
from app.api.orders import serialize_order
from app.core.cache import cache
from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import get_current_user, get_optional_user, require_permissions
from app.core.money import MAX_IRR
from app.models import DigitalAsset, InventoryItem, Order, OrderLine, Payment, Plan, User
from app.models.phase3 import PaymentRefund
from app.schemas.schemas import CheckoutIn, OrderCreatedOut
from app.services import (
    audit,
    baskets,
    cart,
    checkout,
    digital,
    industry,
    notifications,
    orders,
    otp,
    retention,
    shipping,
    sms,
    vault,
    wallet,
)

router = APIRouter(tags=["commerce"])


@router.get("/account/cart")
async def read_cart(
    response: Response, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
):
    response.headers["Cache-Control"] = "private, no-store"
    return await baskets.view(session, user.id)


@router.put("/account/cart")
async def save_cart(
    payload: baskets.CartWrite, response: Response, user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    response.headers["Cache-Control"] = "private, no-store"
    return await baskets.write(session, user.id, payload)


@router.post("/cart/quote")
async def quote(
    basket: cart.Basket, response: Response, user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_session),
):
    response.headers["Cache-Control"] = "private, no-store"
    result = await cart.price(session, basket, user=user)
    for row in result["items"]:
        row.pop("asset_id")
        snapshot = row.pop("_industry", None)
        if snapshot:
            row["industry"] = snapshot
        if not get_settings().store.commerce.variants:
            row.update(barcode=None, options={})
    return result


async def result(session: AsyncSession, payment: Payment) -> OrderCreatedOut:
    order = await session.get(Order, payment.order_id)
    return OrderCreatedOut(
        order=await serialize_order(session, order),
        payment=checkout.payment_view(payment, orders.payment_deadline(order)),
    )


class GuestOtpVerifyIn(BaseModel):
    phone: str = Field(min_length=10, max_length=24)
    code: str = Field(min_length=4, max_length=10)


@router.post("/cart/guest/otp/verify")
async def verify_guest_phone(payload: GuestOtpVerifyIn, session: AsyncSession = Depends(get_session)):
    """Verify a guest buyer's mobile via SMS OTP and return a short-lived proof token."""
    import secrets

    from app.api.auth import _consume_mobile_otp
    from app.services.preferences import preferences

    prefs = await preferences(session)
    if not prefs.auth.mobile_guest_checkout:
        raise HTTPException(403, "تأیید شماره موبایل برای خرید مهمان غیرفعال است")
    phone = await _consume_mobile_otp(payload.phone, payload.code, "guest_verify", session)
    proof = secrets.token_hex(24)
    await cache.set(f"guest_phone_verified:{phone}:{proof}", "1", ttl=1800)
    return {"ok": True, "phone": phone, "guest_phone_proof": proof, "ttl_seconds": 1800}


@router.post("/cart/guest", status_code=201)
async def guest_purchase(
    request: Request, payload: cart.Purchase,
    idempotency_key: str = Header(min_length=8, max_length=128),
    x_guest_token: str = Header(min_length=64, max_length=64),
    session: AsyncSession = Depends(get_session),
) -> OrderCreatedOut:
    client = request.client.host if request.client else "unknown"
    if await cache.incr(f"guest:checkout:{client}", ttl=60) > 15:
        raise HTTPException(429, "Too many checkouts")
    if payload.payment_method == "wallet" or not payload.address:
        raise HTTPException(403, "Guest checkout requires a shipment and an external payment")
    user = await shipping.guest_identity(session, x_guest_token)
    payment_id, prior = await checkout.claim(session, user.id, "guest", payload, idempotency_key)
    if prior:
        await shipping.authorized(session, prior.order_id, x_guest_token, None)
        return await result(session, prior)
    if await session.scalar(select(Order.id).where(Order.user_id == user.id)):
        raise HTTPException(409, "Guest key already used")
    verified_guest_phone = None
    if payload.guest_phone_proof:
        try:
            norm_phone = sms.normalize_iran_phone(payload.address.phone)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        # Consume proof atomically so one OTP cannot authorize multiple guest orders.
        if await cache.compare_delete(f"guest_phone_verified:{norm_phone}:{payload.guest_phone_proof}", "1"):
            verified_guest_phone = norm_phone
        else:
            raise HTTPException(401, "تأیید شماره موبایل مهمان معتبر نیست یا منقضی شده است")
    order, payment = await cart.reserve(
        session, user, payload, payment_id, x_guest_token, verified_guest_phone=verified_guest_phone
    )
    if payment.gateway == "free":
        try:
            await orders.mark_paid(session, payment, reference="free")
        except orders.OrderError as exc:
            raise HTTPException(409, str(exc)) from exc
    else:
        shipping.notify(session, order, "pending")
        await session.commit()
    return await result(session, payment)


@router.post("/cart/checkout", status_code=201)
async def purchase(
    payload: cart.Purchase, idempotency_key: str = Header(min_length=8, max_length=128),
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
) -> OrderCreatedOut:
    payment_id, prior = await checkout.claim(session, user.id, "cart", payload, idempotency_key)
    if prior:
        return await result(session, prior)
    if payload.cart_revision is not None:
        await baskets.consume(session, user.id, payload.cart_revision, [item.model_dump() for item in payload.items])
    order, payment = await cart.reserve(session, user, payload, payment_id)
    if payment.gateway in {"wallet", "free"}:
        try:
            await orders.mark_paid(session, payment, reference=payment.gateway)
        except orders.OrderError as exc:
            raise HTTPException(409, str(exc)) from exc
    else:
        await session.commit()
    return await result(session, payment)


@router.post("/orders/{order_id}/retry")
async def retry(
    order_id: str, idempotency_key: str = Header(min_length=8, max_length=128),
    user: User = Depends(shipping.order_user), session: AsyncSession = Depends(get_session),
) -> OrderCreatedOut:
    payment_id, prior = await checkout.claim(session, user.id, "retry:" + order_id, CheckoutIn(), idempotency_key)
    if prior:
        return await result(session, prior)
    order = await orders._lock_order(session, order_id)
    if not order or order.user_id != user.id or not order.is_cart:
        raise HTTPException(404, "Order not found")
    if (order.status != "pending_payment" or orders.payment_deadline(order) <= datetime.now(UTC)
            or order.payment_method in {"wallet", "cod", "free"} or len(order.payments) >= 5
            or any(p.status != "failed" for p in order.payments)):
        raise HTTPException(409, "No failed initialization to retry")
    payment = await cart.begin_attempt(session, order, user, payment_id)
    await session.commit()
    return await result(session, payment)


class AssetIn(BaseModel):
    filename: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_. -]{0,127}$")
    data: str = Field(min_length=4, max_length=5_592_408)


@router.post("/admin/plans/{plan_id}/asset", status_code=201)
async def upload(
    plan_id: str, payload: AssetIn, admin: User = Depends(require_permissions("catalog")),
    session: AsyncSession = Depends(get_session),
):
    plan = await digital.checked_plan(session, plan_id)
    try:
        size = len(base64.b64decode(payload.data, validate=True))
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(422, "Invalid file") from exc
    if not 0 < size <= min(4 * 1024**2, get_settings().digital_max_file_bytes):
        raise HTTPException(422, "Use a resumable upload for larger files")
    asset = DigitalAsset(filename=payload.filename, encrypted_payload=vault.encrypt_item({"data": payload.data}))
    session.add(asset)
    await session.flush()
    plan.asset_id = asset.id
    audit.log(session, admin.id, "asset_uploaded", entity="plan", entity_id=plan_id, meta={"asset_id": asset.id})
    await _notify_restock(session, plan, 1)
    await session.commit()
    return {"filename": asset.filename}


async def owned_line(
    session: AsyncSession, user: User, order_id: str, line_id: str,
) -> tuple[OrderLine, InventoryItem | None]:
    order = await session.get(Order, order_id)
    if not order or order.user_id != user.id or not order.is_cart:
        raise HTTPException(404, "Order not found")
    line = next((row for row in order.lines if row.id == line_id), None)
    if not line or line.fulfillment == "physical" or line.status != "delivered" or not order.paid_at:
        raise HTTPException(404, "Delivery unavailable")
    if line.expires_at and orders._as_utc(line.expires_at) <= datetime.now(UTC):
        raise HTTPException(410, "Access expired")
    if line.fulfillment == "download":
        return line, None
    item = await session.get(InventoryItem, line.inventory_item_id)
    if not item or item.status != "sold" or item.order_id != order.id or item.plan_id != line.plan_id:
        raise HTTPException(404, "Allocation unavailable")
    return line, item


@router.get("/orders/{order_id}/lines/{line_id}/access")
async def access(
    order_id: str, line_id: str, request: Request, response: Response, user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    line, item = await owned_line(session, user, order_id, line_id)
    response.headers["Cache-Control"] = "private, no-store"
    if line.fulfillment == "download":
        line = await digital.owned_download(session, user.id, order_id, line_id)
        version, files = await digital.bundle(session, line.asset_id)
        if version and files:
            ticket, _ = digital.new_ticket(line.id, files[0].id)
            return await digital.stream_file(session, request, version, files[0], ticket)
        asset, content = await digital.legacy_source(session, line.asset_id)
        return Response(
            content=content,
            media_type="application/octet-stream",
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
                     "Content-Disposition": f'attachment; filename="{asset.filename}"'},
        )
    payload = vault.decrypt_item(item.encrypted_payload)
    fields = ("license_key",) if line.fulfillment == "license" else ("email", "password", "notes")
    result = {key: payload.get(key) for key in fields}
    if payload.get("kind") == "gift_code":
        result["kind"] = "gift_code"
    return result


@router.get("/orders/{order_id}/lines/{line_id}/otp")
async def line_otp(
    order_id: str, line_id: str, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
):
    if "otp" not in get_settings().store.features or "account" not in get_settings().store.commerce.fulfillments:
        raise HTTPException(404, "Not found")
    line, item = await owned_line(session, user, order_id, line_id)
    if line.fulfillment != "account" or not item:
        raise HTTPException(404, "Not found")
    if await cache.incr(f"otp:rate:{user.id}:{order_id}", ttl=60) > 10:
        raise HTTPException(429, "Too many attempts")
    try:
        return await otp.item_otp(session, user, order_id, item)
    except otp.OtpError as exc:
        raise HTTPException(400, str(exc)) from exc


class Refund(BaseModel):
    reference: str | None = Field(default=None, min_length=3, max_length=125, pattern=r"^[a-zA-Z0-9_.:-]+$")
    reason: str = Field(min_length=3, max_length=250)
    refund_shipping: bool = True
    method: Literal["auto", "wallet", "manual_bank"] = "auto"


@router.post("/admin/orders/{order_id}/lines/{line_id}/refund")
async def refund(
    order_id: str, line_id: str, payload: Refund, admin: User = Depends(require_permissions("orders", "finance")),
    session: AsyncSession = Depends(get_session),
):
    order = await orders._lock_order(session, order_id)
    if not order or not order.is_cart:
        raise HTTPException(404, "Cart order not found")
    line = next((row for row in order.lines if row.id == line_id), None)
    if not line:
        raise HTTPException(404, "Line not found")
    use_wallet = (
        payload.method == "wallet"
        or (payload.method == "auto" and order.payment_method == "wallet")
    )
    forfeit_freight = (
        line.fulfillment == "physical" and (line.status == "returned" or bool(line.returned_at))
        and not payload.refund_shipping
    )
    freight_refund = 0 if forfeit_freight else line.freight
    cod_fee_refund = 0 if forfeit_freight else (line.cod_fee or 0)
    merchandise_refund = line.amount - line.freight - (line.cod_fee or 0) - line.tax
    refund_amount = merchandise_refund + line.tax + freight_refund + cod_fee_refund
    if refund_amount and not use_wallet and not payload.reference:
        raise HTTPException(422, "Supply the confirmed external refund reference")
    reference = (
        "wallet:" + line.id
        if use_wallet
        else (order.payment_method if payload.method == "auto" else "manual_bank") + ":" + (payload.reference or line.id)
    )
    if line.refunded_at and line.refund_reference == reference:
        return {"status": order.status, "refunded_amount": line.refunded_amount}
    refundable = {"processing", "returned"} if line.fulfillment == "physical" else {"delivered"}
    paid_payment = next((p for p in order.payments if p.status == "paid"), None)
    if not order.paid_at or line.status not in refundable or not paid_payment:
        raise HTTPException(409, "Not refundable")

    if use_wallet and refund_amount:
        if order.currency != "IRR":
            raise HTTPException(422, "بازپرداخت به کیف پول فقط برای سفارش‌های ریالی مجاز است")
        buyer = await session.get(User, order.user_id, with_for_update=True, populate_existing=True)
        if not buyer or not buyer.is_active:
            raise HTTPException(409, "بازپرداخت به کیف پول برای حساب مهمان ممکن نیست")
        if buyer.wallet_balance + refund_amount > MAX_IRR:
            raise HTTPException(409, "Wallet limit exceeded")
        await wallet.credit(session, buyer, refund_amount, kind="refund", reference=line.id, description="Refund")
    if line.inventory_item_id:
        item = await session.get(InventoryItem, line.inventory_item_id, with_for_update=True)
        if item and item.order_id == order.id and item.status == "sold":
            if (line.fulfillment == "physical" and line.status == "processing"
                    and (not item.expires_on or item.expires_on >= industry.today())):
                item.status, item.order_id, item.sold_at = "available", None, None
                line.restocked = True
                await _notify_restock(session, await session.get(Plan, line.plan_id), 1)
            else:
                item.status = "disabled"
    now = datetime.now(UTC)
    line.refunded_at, line.status, line.refund_reference = now, "refunded", reference
    line.refunded_amount = refund_amount
    if order.currency == "IRR" and refund_amount:
        session.add(
            PaymentRefund(
                order_id=order.id,
                order_line_id=line.id,
                payment_id=paid_payment.id,
                actor_id=admin.id,
                method="wallet" if use_wallet else "manual_bank",
                amount_irr=refund_amount,
                merchandise_irr=merchandise_refund,
                freight_irr=freight_refund,
                tax_irr=line.tax,
                cod_fee_irr=cod_fee_refund,
                reference=reference,
                reason=payload.reason,
                created_at=now,
            )
        )
    shipping.summarize(order, now)
    if order.shipment:
        shipping.notify(session, order, "refunded")
    if order.currency == "IRR":
        buyer_row = await session.get(User, order.user_id)
        notifications.enqueue(
            session,
            "refund_issued",
            {
                "order_id": order.id,
                "amount_irr": refund_amount,
                "reason": payload.reason,
            },
            user_id=order.user_id if (buyer_row and buyer_row.is_active) else None,
            email=buyer_row.email if buyer_row else None,
            phone=buyer_row.phone if buyer_row else None,
            dedupe_key=f"refund:{line.id}",
        )
    audit.log(session, admin.id, "line_refund", entity="order_line", entity_id=line.id, meta={
        "reason": payload.reason,
        "reference": reference,
        "amount": refund_amount,
        "currency": line.currency,
        "refund_shipping": not forfeit_freight,
        "method": "wallet" if use_wallet else "manual_bank",
    })
    await retention.on_order_refunded(session, order, line.id, now)
    try:
        await session.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "Refund reference already used") from exc
    return {"status": order.status, "refunded_amount": refund_amount}
