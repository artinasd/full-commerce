"""Production-grade Zarinpal v4, simulated dev checkout, and verified crypto relay init."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import httpx

from app.core.config import get_settings
from app.models import Order, Payment, Plan
from app.services import checkout

logger = logging.getLogger(__name__)

# Official Zarinpal v4 definitive (non-retryable) rejection codes for verify
_DEFINITIVE_VERIFY_ERRORS = {-9, -10, -11, -15, -16, -17, -50, -51, -52, -53, -54, -55}
# Transient/retryable Zarinpal error codes
_RETRYABLE_ERRORS = {-12, -18, -19}

_transport_override: httpx.AsyncBaseTransport | None = None


def set_transport_override(transport: httpx.AsyncBaseTransport | None) -> None:
    """Install a deterministic httpx transport during contract tests."""
    global _transport_override
    _transport_override = transport


class PaymentError(Exception):
    def __init__(self, message: str, *, code: int | str | None = None, retryable: bool = True):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


@dataclass
class PaymentInit:
    gateway: str
    authority: str | None
    payment_url: str
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class ZarinpalVerification:
    ref_id: str
    code: int
    already_verified: bool = False
    card_pan: str | None = None
    card_hash: str | None = None
    fee: int | None = None
    fee_type: str | None = None


@dataclass
class ZarinpalInquiry:
    status: str  # VERIFIED | PAID | IN_BANK | FAILED | REVERSED
    raw: dict[str, Any] = field(default_factory=dict)


def _zarinpal_base() -> str:
    settings = get_settings()
    return "https://sandbox.zarinpal.com" if settings.zarinpal_sandbox else "https://payment.zarinpal.com"


async def create_payment(
    payment: Payment,
    order: Order,
    plan: Plan | None,
    product_name: str = "",
    *,
    mobile: str | None = None,
    email: str | None = None,
) -> PaymentInit:
    if payment.amount <= 0:
        raise PaymentError("مبلغ پرداخت نامعتبر است", retryable=False)
    if payment.gateway == "rial" and checkout.rial_enabled():
        return await _create_rial(payment, order, product_name, mobile=mobile, email=email)
    if payment.gateway == "bnpl":
        return await _create_bnpl(payment, order, product_name)
    if payment.gateway == "crypto" and checkout.crypto_enabled() and payment.currency == "USDT":
        return _create_crypto(payment, order)
    raise PaymentError(f"Unsupported gateway: {payment.gateway}", retryable=False)


async def _create_rial(
    payment: Payment,
    order: Order,
    product_name: str,
    *,
    mobile: str | None = None,
    email: str | None = None,
) -> PaymentInit:
    settings = get_settings()
    if payment.currency != "IRR" or not checkout.rial_amount_allowed(payment.amount):
        raise PaymentError("مبلغ خارج از محدوده مجاز درگاه است", retryable=False)
    if not settings.zarinpal_merchant_id:
        if settings.is_production:
            raise PaymentError("پرداخت آزمایشی غیرفعال است", retryable=False)
        url = f"{settings.api_url}/api/payments/mock/{payment.id}/pay"
        return PaymentInit(
            gateway="rial",
            authority=f"mock-{payment.id}",
            payment_url=url,
            payload={"mock": True},
        )
    if settings.is_production and (
        settings.zarinpal_sandbox or not settings.payment_callback_base.startswith("https://")
    ):
        raise PaymentError("پیکربندی درگاه زرین‌پال در محیط واقعی معتبر نیست", retryable=False)
    base = _zarinpal_base()
    callback = f"{settings.payment_callback_base.rstrip('/')}/api/payments/zarinpal/callback"
    metadata: dict[str, Any] = {"order_id": order.id}
    if mobile:
        metadata["mobile"] = mobile
    if email:
        metadata["email"] = email
    body = {
        "merchant_id": settings.zarinpal_merchant_id.strip(),
        "amount": int(payment.amount),
        "currency": "IRR",
        "callback_url": callback,
        "description": (
            f"{product_name} — order {order.id[:8]}"
            if settings.store.english
            else f"خرید {product_name} — سفارش {order.id[:8]}"
        )[:500],
        "metadata": metadata,
    }
    try:
        async with httpx.AsyncClient(timeout=15, transport=_transport_override) as client:
            response = await client.post(f"{base}/pg/v4/payment/request.json", json=body)
            raw = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Zarinpal payment request transport failure for payment %s", payment.id)
        raise PaymentError("درگاه پرداخت در دسترس نیست", retryable=True) from exc

    details = raw.get("data") if isinstance(raw, dict) and isinstance(raw.get("data"), dict) else None
    errors = raw.get("errors") if isinstance(raw, dict) and isinstance(raw.get("errors"), dict) else {}
    if not details or response.is_error or details.get("code") != 100 or not details.get("authority"):
        code = details.get("code") if details else errors.get("code")
        logger.warning("Zarinpal rejected payment %s request (code=%s)", payment.id, code)
        raise PaymentError(f"درگاه پرداخت درخواست را نپذیرفت (کد {code})", code=code, retryable=False)
    authority = str(details["authority"]).strip()
    return PaymentInit(
        gateway="zarinpal",
        authority=authority,
        payment_url=f"{base}/pg/StartPay/{authority}",
        payload={"code": 100, "sandbox": settings.zarinpal_sandbox},
    )


async def verify_zarinpal_detailed(
    payment: Payment, authority: str, status: str
) -> ZarinpalVerification | None:
    """Verify a Zarinpal v4 payment, distinguishing definitive rejection from transient failures.

    Returns ZarinpalVerification on code 100 (verified) or 101 (already verified),
    None on definitive rejection / non-OK status, and raises PaymentError on transient errors.
    """
    settings = get_settings()
    if (
        payment.gateway != "rial"
        or payment.currency != "IRR"
        or payment.authority != authority
        or payment.amount <= 0
        or status != "OK"
        or not settings.zarinpal_merchant_id
        or not checkout.rial_enabled()
        or (payment.payload or {}).get("mock")
        or (payment.payload or {}).get("sandbox", settings.zarinpal_sandbox) != settings.zarinpal_sandbox
    ):
        return None
    body = {
        "merchant_id": settings.zarinpal_merchant_id.strip(),
        "amount": int(payment.amount),
        "authority": authority,
    }
    try:
        async with httpx.AsyncClient(timeout=15, transport=_transport_override) as client:
            response = await client.post(f"{_zarinpal_base()}/pg/v4/payment/verify.json", json=body)
            raw = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Zarinpal verify transient failure for payment %s", payment.id)
        raise PaymentError("تأیید پرداخت موقتاً در دسترس نیست", retryable=True) from exc

    if response.status_code >= 500 or response.status_code == 429:
        raise PaymentError("تأیید پرداخت موقتاً در دسترس نیست", retryable=True)

    if not isinstance(raw, dict):
        raise PaymentError("پاسخ درگاه پرداخت نامعتبر است", retryable=True)

    # Zarinpal v4 returns data=[] (list) and errors={code:...} on HTTP 400 rejections
    details = raw.get("data") if isinstance(raw.get("data"), dict) else {}
    errors = raw.get("errors") if isinstance(raw.get("errors"), dict) else {}
    code = details.get("code")
    if code in (100, 101):
        ref = str(details.get("ref_id") or "").strip()
        if ref and len(ref) <= 160:
            return ZarinpalVerification(
                ref_id=ref.lower(),
                code=int(code),
                already_verified=(code == 101),
                card_pan=str(details["card_pan"]) if details.get("card_pan") else None,
                card_hash=str(details["card_hash"]) if details.get("card_hash") else None,
                fee=int(details["fee"]) if isinstance(details.get("fee"), int) else None,
                fee_type=str(details["fee_type"]) if details.get("fee_type") else None,
            )
    err_code = errors.get("code")
    if err_code in _RETRYABLE_ERRORS:
        raise PaymentError("تأیید پرداخت موقتاً با محدودیت مواجه شد", code=err_code, retryable=True)
    if err_code in _DEFINITIVE_VERIFY_ERRORS or response.status_code in (400, 422):
        payment.payload = {**(payment.payload or {}), "zarinpal_error_code": err_code or code}
        return None
    return None


async def verify_zarinpal(payment: Payment, authority: str, status: str) -> str | None:
    result = await verify_zarinpal_detailed(payment, authority, status)
    return result.ref_id if result else None


_ORIG_VERIFY_ZARINPAL = verify_zarinpal


async def inquiry_zarinpal(authority: str) -> ZarinpalInquiry | None:
    """Query live transaction status via Zarinpal v4 inquiry.json (never replaces verify!)."""
    settings = get_settings()
    if not settings.zarinpal_merchant_id or not authority or authority.startswith("mock-"):
        return None
    body = {"merchant_id": settings.zarinpal_merchant_id.strip(), "authority": authority}
    try:
        async with httpx.AsyncClient(timeout=15, transport=_transport_override) as client:
            response = await client.post(f"{_zarinpal_base()}/pg/v4/payment/inquiry.json", json=body)
            raw = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise PaymentError("استعلام وضعیت تراکنش موقتاً در دسترس نیست", retryable=True) from exc
    if response.status_code >= 500 or response.status_code == 429:
        raise PaymentError("استعلام وضعیت تراکنش موقتاً در دسترس نیست", retryable=True)
    details = raw.get("data") if isinstance(raw, dict) and isinstance(raw.get("data"), dict) else {}
    status_val = str(details.get("status") or "").strip().upper()
    if status_val:
        return ZarinpalInquiry(status=status_val, raw=details)
    return None


async def fetch_unverified_zarinpal() -> list[dict[str, Any]]:
    """Fetch up to 100 paid-but-unverified transactions from Zarinpal v4 unVerified.json."""
    settings = get_settings()
    if not settings.zarinpal_merchant_id or not checkout.rial_enabled():
        return []
    body = {"merchant_id": settings.zarinpal_merchant_id.strip()}
    try:
        async with httpx.AsyncClient(timeout=15, transport=_transport_override) as client:
            response = await client.post(f"{_zarinpal_base()}/pg/v4/payment/unVerified.json", json=body)
            raw = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise PaymentError("دریافت فهرست تراکنش‌های تأییدنشده ناموفق بود", retryable=True) from exc
    if response.is_error or not isinstance(raw, dict):
        return []
    details = raw.get("data") if isinstance(raw.get("data"), dict) else {}
    authorities = details.get("authorities") or []
    return [row for row in authorities if isinstance(row, dict) and row.get("authority")]


async def reverse_zarinpal(payment: Payment) -> dict[str, Any]:
    """Reverse a verified Zarinpal transaction within the official 30-minute window.

    Requires the server egress IP to be whitelisted in Zarinpal's merchant dashboard (error -62 otherwise).
    """
    settings = get_settings()
    if (
        payment.gateway != "rial"
        or not payment.authority
        or (payment.payload or {}).get("mock")
        or not settings.zarinpal_merchant_id
    ):
        raise PaymentError("این تراکنش قابل ریورس مستقیم در زرین‌پال نیست", retryable=False)
    body = {"merchant_id": settings.zarinpal_merchant_id.strip(), "authority": payment.authority}
    try:
        async with httpx.AsyncClient(timeout=15, transport=_transport_override) as client:
            response = await client.post(f"{_zarinpal_base()}/pg/v4/payment/reverse.json", json=body)
            raw = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise PaymentError("ارتباط با سرویس ریورس زرین‌پال برقرار نشد", retryable=True) from exc
    details = raw.get("data") if isinstance(raw, dict) and isinstance(raw.get("data"), dict) else {}
    errors = raw.get("errors") if isinstance(raw, dict) and isinstance(raw.get("errors"), dict) else {}
    code = details.get("code")
    if code == 100:
        return {"ok": True, "code": 100, "message": "تراکنش با موفقیت ریورس شد"}
    err_code = errors.get("code")
    if err_code == -62:
        raise PaymentError(
            "IP سرور در پنل زرین‌پال مجاز نشده است (کد -62). استرداد باید به‌صورت دستی انجام شود.",
            code=-62,
            retryable=False,
        )
    if err_code == -61:
        raise PaymentError(
            "مهلت ۳۰ دقیقه‌ای ریورس درگاه پایان یافته است (کد -61). لطفاً استرداد بانکی دستی ثبت کنید.",
            code=-61,
            retryable=False,
        )
    raise PaymentError(
        f"ریورس درگاه زرین‌پال ناموفق بود (کد {err_code or code})",
        code=err_code or code,
        retryable=False,
    )


async def _create_bnpl(payment: Payment, order: Order, product_name: str) -> PaymentInit:
    settings = get_settings()
    if settings.is_production or settings.bnpl_api_key or not settings.bnpl_enabled:
        raise PaymentError("پرداخت اقساطی در دسترس نیست", retryable=False)
    return PaymentInit(
        gateway="bnpl",
        authority=f"mock-bnpl-{payment.id}",
        payment_url=f"{settings.api_url}/api/payments/mock/{payment.id}/pay",
        payload={"mock": True, "installments": max(2, settings.bnpl_installments)},
    )


def format_crypto_amount(payment: Payment) -> str:
    if payment.currency in {"USDT", "TON"}:
        return f"{Decimal(payment.amount) / Decimal(100):.2f}"
    return str(payment.amount)


def _create_crypto(payment: Payment, order: Order) -> PaymentInit:
    settings = get_settings()
    formatted_amount = format_crypto_amount(payment)
    if payment.currency == "USDT" and settings.crypto_usdt_trc20_address:
        return PaymentInit(
            gateway="crypto",
            authority=f"usdt-{payment.id}",
            payment_url=f"{settings.frontend_url}/pay/crypto/{payment.id}",
            payload={
                "network": "TRC20",
                "address": settings.crypto_usdt_trc20_address,
                "amount": formatted_amount,
                "memo": order.id,
            },
        )
    if settings.is_production:
        raise PaymentError("پرداخت آزمایشی غیرفعال است", retryable=False)
    url = f"{settings.api_url}/api/payments/mock/{payment.id}/pay"
    return PaymentInit(
        gateway="crypto",
        authority=f"mock-{payment.id}",
        payment_url=url,
        payload={"mock": True},
    )
