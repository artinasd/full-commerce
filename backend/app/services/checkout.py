"""Shared pricing and retry handling for orders, renewals and top-ups."""

import hmac
import json
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.money import MAX_IRR, MAX_USDT_CENTS
from app.models import Payment, Plan
from app.models.models import CheckoutRequest, new_id
from app.schemas.schemas import CheckoutIn, CheckoutQuote, PaymentOut, PurchaseIn


def rial_enabled() -> bool:
    settings = get_settings()
    if "rial" not in settings.store.providers:
        return False
    return not settings.is_production or bool(
        settings.zarinpal_merchant_id.strip()
        and not settings.zarinpal_sandbox
        and settings.payment_callback_base.startswith("https://")
    )


def rial_amount_allowed(amount: int) -> bool:
    settings = get_settings()
    return settings.zarinpal_min_irr <= amount <= settings.zarinpal_max_irr


def cod_allowed_by_store() -> bool:
    settings = get_settings()
    return (
        "cod" in settings.store.providers
        and settings.store.currency != "USDT"
        and "physical" in settings.store.commerce.fulfillments
    )


def crypto_enabled() -> bool:
    settings = get_settings()
    if "crypto" not in settings.store.providers:
        return False
    return not settings.is_production or bool(
        settings.crypto_verified_relay_enabled
        and settings.crypto_usdt_trc20_address.strip()
        and len(settings.crypto_webhook_secret.strip()) >= 32
        and not settings.crypto_webhook_secret.startswith("change-me")
    )


def payment_view(payment: Payment, deadline: datetime | None = None) -> PaymentOut:
    result = PaymentOut.model_validate(payment)
    result.payment_deadline = deadline
    if payment.status != "pending" or (deadline and deadline <= datetime.now(UTC)):
        result.payment_url = None
        if payment.status == "pending":
            result.status = "expired"
    elif get_settings().is_production and (
        payment.payload.get("mock")
        or payment.payload.get("sandbox")
        or payment.gateway == "bnpl"
        or (payment.gateway == "rial" and not rial_enabled())
        or (
            payment.gateway == "crypto"
            and (
                not crypto_enabled()
                or payment.payload.get("address") != get_settings().crypto_usdt_trc20_address
            )
        )
    ):
        result.payment_url = None
        result.status = "unavailable"
    return result


def usdt_cents(plan: Plan, final_irr: int) -> int:
    if not plan.price_usdt or plan.price_usdt <= 0 or plan.price_irr <= 0:
        return 0
    value = Decimal(str(plan.price_usdt)) * 100 * final_irr / plan.price_irr
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def quote(
    plan: Plan, final_irr: int | None = None, *, cart_unit: bool = False, allow_cart_discount: bool = False
) -> CheckoutQuote:
    settings = get_settings()
    irr = plan.price_irr if final_irr is None else final_irr
    amounts = {}
    valid_term = plan.fulfillment in {"physical", "license"} or 0 < (plan.duration_days or 0) <= 36500
    if plan.is_active and 0 < irr <= plan.price_irr <= MAX_IRR and valid_term:
        # A cart unit can be below the floor. A unit above the ceiling can
        # enter campaign pricing internally before the final gateway check.
        eligible_rial = rial_amount_allowed(irr) or (
            cart_unit and (irr <= settings.zarinpal_max_irr or allow_cart_discount)
        )
        if rial_enabled() and eligible_rial:
            amounts["rial"] = irr
        # The existing installment integration has no provider confirmation API.
        if (
            not settings.is_production
            and "bnpl" in settings.store.providers
            and settings.bnpl_enabled
            and not settings.bnpl_api_key
            and irr >= settings.bnpl_min_irr
        ):
            amounts["bnpl"] = irr
        cents = usdt_cents(plan, irr)
        if crypto_enabled() and 0 < cents <= MAX_USDT_CENTS:
            amounts["crypto"] = cents
        if "wallet" in settings.store.providers:
            amounts["wallet"] = irr
    return CheckoutQuote(
        amounts=amounts, duration_days=plan.duration_days or 0, installments=max(2, settings.bnpl_installments)
    )


async def claim(
    session: AsyncSession, user_id: str, action: str, payload: CheckoutIn, header: str | None
) -> tuple[str, Payment | None]:
    """Claim the intent in the same transaction as the payment. Concurrent inserts wait for commit."""
    key = header or payload.idempotency_key
    payment_id = new_id()
    if not key and not get_settings().is_production:
        return payment_id, None
    if (
        not key
        or key.strip() != key
        or not 8 <= len(key) <= 128
        or (header and payload.idempotency_key not in (None, header))
    ):
        raise HTTPException(400, "شناسه درخواست معتبر لازم است")
    if (
        isinstance(payload, PurchaseIn)
        and get_settings().is_production
        and (payload.expected_amount is None or payload.expected_duration_days is None)
    ):
        raise HTTPException(400, "مبلغ و مدت پلن را تأیید کنید")
    request = {"action": action, **payload.model_dump(mode="json", exclude={"idempotency_key"})}
    for item in request.get("items", []):
        if customizations := item.pop("customizations", None):
            item["customizations_fingerprint"] = hmac.digest(
                get_settings().secret_key.encode(), json.dumps(customizations, sort_keys=True).encode(), "sha256"
            ).hex()
    for field in ("address", "customer_note", "guest_phone_proof"):
        private_value = request.pop(field, None)
        if private_value:
            request[f"{field}_fingerprint"] = hmac.digest(
                get_settings().secret_key.encode(), json.dumps(private_value, sort_keys=True).encode(), "sha256"
            ).hex()
    for optional_field in ("destination", "coupon", "cart_revision", "delivery_quote", "grocery_request"):
        if request.get(optional_field) is None:
            request.pop(optional_field, None)
    insert = sqlite_insert if session.get_bind().dialect.name == "sqlite" else pg_insert
    statement = (
        insert(CheckoutRequest)
        .values(user_id=user_id, key=key, request=request, payment_id=payment_id)
        .on_conflict_do_nothing()
        .returning(CheckoutRequest.payment_id)
    )
    if await session.scalar(statement):
        return payment_id, None
    prior = await session.get(CheckoutRequest, (user_id, key))
    if prior is None or prior.request != request:
        raise HTTPException(409, "این شناسه برای درخواست دیگری استفاده شده است")
    payment = await session.get(Payment, prior.payment_id)
    if payment is None:
        raise HTTPException(409, "پرداخت قبلی نیاز به بررسی دارد")
    return prior.payment_id, payment
