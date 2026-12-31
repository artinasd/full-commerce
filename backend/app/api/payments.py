from __future__ import annotations

import hmac
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import get_current_user, get_optional_user, permissions_for
from app.core.money import MAX_IRR
from app.models import Order, Payment, User
from app.schemas.schemas import PaymentOut, ReferralOut, TopupIn, WalletOut, WalletTransactionOut
from app.services import checkout, referral, shipping, wallet
from app.services import orders as orders_service
from app.services import payments as payments_service

router = APIRouter(tags=["payments"])


def _frontend_base(request: Request) -> str:
    settings = get_settings()
    referer = request.headers.get("referer") or ""
    if referer:
        parsed = urlparse(referer)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            origin = f"{parsed.scheme}://{parsed.netloc}"
            allowed = {settings.frontend_url.rstrip("/"), *[o.rstrip("/") for o in settings.cors_origin_list]}
            if origin in allowed or parsed.hostname in ("localhost", "127.0.0.1"):
                return origin
    return settings.frontend_url.rstrip("/")


@router.get("/payments/{payment_id}", response_model=PaymentOut)
async def get_payment(
    payment_id: str, request: Request,
    user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_session),
) -> PaymentOut:
    payment = await session.get(Payment, payment_id)
    user = await shipping.authorized(session, payment.order_id if payment else "", request.headers.get("x-guest-token"), user)
    if payment is None or (payment.user_id != user.id and "finance" not in permissions_for(user)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="پرداخت پیدا نشد")
    order = await session.get(Order, payment.order_id) if payment.order_id else None
    result = checkout.payment_view(payment, orders_service.payment_deadline(order) if order else None)
    if payment.user_id != user.id:
        result.payment_url, result.payload = None, {}
    return result


@router.get("/payments/mock/{payment_id}/pay")
async def mock_pay(
    payment_id: str, request: Request, session: AsyncSession = Depends(get_session)
) -> RedirectResponse:
    settings = get_settings()
    payment = await session.get(Payment, payment_id)
    if payment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="پرداخت پیدا نشد")
    if not (payment.payload or {}).get("mock") or settings.is_production:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="پرداخت آزمایشی در دسترس نیست")
    await orders_service.mark_paid(session, payment, reference="mock")
    base = _frontend_base(request)
    if payment.kind == "topup":
        return RedirectResponse(f"{base}/dashboard/wallet?paid=1", status_code=302)
    return RedirectResponse(f"{base}/orders/{payment.order_id}?paid=1", status_code=302)


async def _settle(session: AsyncSession, payment: Payment, reference: str) -> None:
    try:
        await orders_service.mark_paid(session, payment, reference=reference, settlement_id=reference)
    except (orders_service.SettlementConflict, IntegrityError) as exc:
        await session.rollback()
        raise HTTPException(409, "تعارض در شناسه یا وضعیت تراکنش") from exc


@router.get("/payments/zarinpal/callback")
async def zarinpal_callback(
    Authority: str = "",
    Status: str = "",
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    payment = await session.scalar(
        select(Payment).where(Payment.gateway == "rial", Payment.authority == Authority)
    )
    if not Authority or payment is None or (payment.payload or {}).get("mock"):
        raise HTTPException(404, "تراکنش پیدا نشد")
    if payment.status not in {"paid", "payment_review"}:
        if Status == "OK":
            try:
                if payments_service.verify_zarinpal is not payments_service._ORIG_VERIFY_ZARINPAL:
                    ref = await payments_service.verify_zarinpal(payment, Authority, Status)
                    verified = (
                        payments_service.ZarinpalVerification(ref_id=ref, code=100)
                        if ref
                        else None
                    )
                else:
                    verified = await payments_service.verify_zarinpal_detailed(payment, Authority, Status)
            except payments_service.PaymentError as exc:
                raise HTTPException(503, str(exc)) from exc
            if verified:
                extra = {
                    k: v
                    for k, v in {
                        "card_pan": verified.card_pan,
                        "card_hash": verified.card_hash,
                        "gateway_fee": verified.fee,
                        "gateway_fee_type": verified.fee_type,
                    }.items()
                    if v is not None
                }
                if extra:
                    payment.payload = {**(payment.payload or {}), **extra}
                await _settle(session, payment, verified.ref_id)
            else:
                await session.execute(
                    update(Payment)
                    .where(
                        Payment.id == payment.id,
                        Payment.status == "pending",
                        Payment.verified_at.is_(None),
                    )
                    .values(status="failed")
                )
                await session.commit()
                await session.refresh(payment)
        elif payment.status == "pending":
            # Mark locally failed so buyer can retry immediately; worker unVerified.json & /check still recover rare debits
            await session.execute(
                update(Payment)
                .where(
                    Payment.id == payment.id,
                    Payment.status == "pending",
                    Payment.verified_at.is_(None),
                )
                .values(status="failed", payload={**(payment.payload or {}), "callback_status": Status or "NOK"})
            )
            await session.commit()
            await session.refresh(payment)
    # A browser return with no confirmation must never reverse a prior settlement.
    path = "/dashboard/wallet" if payment.kind == "topup" else f"/orders/{payment.order_id}"
    order = await session.get(Order, payment.order_id) if payment.order_id else None
    in_review = payment.status == "payment_review" or (
        order is not None and order.status == "payment_review"
    )
    result = "review" if in_review else ("paid" if payment.status == "paid" else "failed")
    return RedirectResponse(f"{get_settings().frontend_url}{path}?{result}=1", status_code=302)


@router.post("/payments/{payment_id}/check", response_model=PaymentOut)
async def check_payment_status(
    payment_id: str,
    request: Request,
    user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_session),
) -> PaymentOut:
    """On-demand status check & recovery for pending or interrupted Zarinpal payments."""
    client_ip = request.client.host if request.client else "unknown"
    if (
        await cache.incr(f"pay-check:ip:{client_ip}", ttl=60) > 30
        or await cache.incr(f"pay-check:id:{payment_id}", ttl=60) > 12
    ):
        raise HTTPException(status_code=429, detail="تعداد بررسی‌های وضعیت زیاد است؛ کمی صبر کنید")
    payment = await session.get(Payment, payment_id)
    user = await shipping.authorized(
        session, payment.order_id if payment else "", request.headers.get("x-guest-token"), user
    )
    if payment is None or (payment.user_id != user.id and "finance" not in permissions_for(user)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="پرداخت پیدا نشد")
    if (
        payment.gateway == "rial"
        and payment.status in {"pending", "expired", "failed"}
        and payment.authority
        and not (payment.payload or {}).get("mock")
        and checkout.rial_enabled()
    ):
        try:
            inquiry = await payments_service.inquiry_zarinpal(payment.authority)
            if inquiry and inquiry.status in {"PAID", "VERIFIED"}:
                verified = await payments_service.verify_zarinpal_detailed(
                    payment, payment.authority, "OK"
                )
                if verified:
                    await _settle(session, payment, verified.ref_id)
        except payments_service.PaymentError as exc:
            raise HTTPException(503, str(exc)) from exc
    order = await session.get(Order, payment.order_id) if payment.order_id else None
    result = checkout.payment_view(payment, orders_service.payment_deadline(order) if order else None)
    if payment.user_id != user.id:
        result.payment_url, result.payload = None, {}
    return result


@router.get("/payments/bnpl/callback")
async def bnpl_callback() -> None:
    raise HTTPException(503, "تأیید پرداخت اقساطی در دسترس نیست")


class CryptoWebhookIn(BaseModel):
    payment_id: str
    network: str | None = None
    address: str | None = None
    memo: str | None = None
    confirmed: bool = False
    tx_hash: str
    amount: str | None = None
    currency: str | None = None


@router.post("/payments/webhook/crypto")
async def crypto_webhook(
    payload: CryptoWebhookIn,
    x_crypto_secret: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> dict:
    settings = get_settings()
    if (
        not settings.crypto_webhook_secret
        or not x_crypto_secret
        or not hmac.compare_digest(x_crypto_secret, settings.crypto_webhook_secret)
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="امضای وب‌هوک نامعتبر است")
    tx_hash = payload.tx_hash.strip().lower()
    if not tx_hash or len(tx_hash) > 160 or not payload.amount or payload.currency != "USDT":
        raise HTTPException(400, "مشخصات تراکنش نامعتبر است")
    payment = await session.get(Payment, payload.payment_id)
    if not payment or payment.gateway != "crypto" or payment.kind != "order" or payment.currency != "USDT":
        raise HTTPException(404, "پرداخت رمزارزی پیدا نشد")
    if settings.is_production:
        # This endpoint accepts only settlement attestations from the merchant's verified relay.
        if not checkout.crypto_enabled() or payment.payload.get("mock"):
            raise HTTPException(503, "تأیید رمزارز غیرفعال است")
        if (
            not payload.confirmed
            or payload.network != "TRC20"
            or payment.payload.get("network") != payload.network
            or payload.address != settings.crypto_usdt_trc20_address
            or payload.address != payment.payload.get("address")
            or payload.memo != payment.order_id
            or payload.memo != payment.payload.get("memo")
            or len(tx_hash) != 64
            or any(c not in "0123456789abcdef" for c in tx_hash)
        ):
            raise HTTPException(400, "تأیید انتقال با سفارش مطابقت ندارد")
    try:
        paid = Decimal(payload.amount)
    except InvalidOperation as exc:
        raise HTTPException(400, "مبلغ نامعتبر است") from exc
    if not paid.is_finite() or paid <= 0 or paid != Decimal(payment.amount) / 100:
        raise HTTPException(400, "مبلغ با مبلغ سفارش مطابقت ندارد")
    await _settle(session, payment, tx_hash)
    return {"ok": True}


@router.get("/wallet/methods")
async def wallet_methods() -> list[str]:
    return ["rial"] if checkout.rial_enabled() else []


@router.post("/wallet/topup", response_model=PaymentOut, status_code=status.HTTP_201_CREATED)
async def wallet_topup(
    payload: TopupIn,
    idempotency_key: str | None = Header(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> PaymentOut:
    payment_id, prior = await checkout.claim(session, user.id, "topup", payload, idempotency_key)
    if prior:
        return checkout.payment_view(prior)
    if payload.gateway != "rial" or not checkout.rial_enabled():
        raise HTTPException(400, "روش پرداخت برای شارژ کیف پول در دسترس نیست")
    if not checkout.rial_amount_allowed(payload.amount_irr):
        raise HTTPException(422, "مبلغ خارج از محدوده مجاز درگاه است")
    if user.wallet_balance + payload.amount_irr > MAX_IRR:
        raise HTTPException(409, "Wallet limit exceeded")
    payment = Payment(
        id=payment_id,
        user_id=user.id,
        gateway="rial",
        kind="topup",
        amount=payload.amount_irr,
        currency="IRR",
        status="pending",
    )
    session.add(payment)
    await session.flush()
    order_stub = Order(id=payment.id, user_id=user.id, plan_id="", amount_irr=payload.amount_irr)
    try:
        init = await payments_service.create_payment(payment, order_stub, None, "شارژ کیف پول")
    except payments_service.PaymentError as exc:
        raise HTTPException(502, str(exc)) from exc
    payment.authority = init.authority
    payment.payment_url = init.payment_url
    payment.payload = init.payload
    await session.commit()
    return PaymentOut.model_validate(payment)


@router.get("/wallet", response_model=WalletOut)
async def get_wallet(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> WalletOut:
    transactions = await wallet.list_transactions(session, user.id)
    return WalletOut(
        balance=user.wallet_balance,
        transactions=[WalletTransactionOut.model_validate(t) for t in transactions],
    )


@router.get("/referral", response_model=ReferralOut)
async def get_referral(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> ReferralOut:
    return ReferralOut(**await referral.referral_summary(session, user))
