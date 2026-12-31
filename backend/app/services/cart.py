"""Cart pricing, advanced shipping/COD quoting, per-unit allocation and delivery."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.money import MAX_IRR, MAX_USDT_CENTS
from app.models import InventoryItem, Order, OrderLine, Payment, Plan, Product, User
from app.schemas.schemas import CheckoutIn
from app.services import (
    campaigns,
    checkout,
    courses,
    grocery,
    industry,
    inventory,
    locations,
    notifications,
    payments,
    postal_verification,
    shipping,
    vault,
    wallet,
)
from app.services.normalization import normalize
from app.services.preferences import preferences


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str = Field(min_length=1, max_length=36)
    quantity: int = Field(strict=True, ge=1)
    customizations: industry.Selections = Field(default_factory=dict)


class Basket(BaseModel):
    model_config = ConfigDict(extra="forbid")
    destination: str | None = Field(default=None, max_length=10)
    location: shipping.LocationInput | None = None
    shipping_method: str | None = Field(default=None, max_length=48)
    shipping_selection: dict[str, shipping.GroupSelection] | None = None
    items: list[Item] = Field(min_length=1)
    coupon: campaigns.Code | None = None
    grocery_request: str | None = Field(default=None, min_length=1, max_length=36)
    delivery_quote: industry.Identifier | None = None

    @field_validator("coupon")
    @classmethod
    def normalize_coupon(cls, value: str | None) -> str | None:
        return value.upper() if value else None

    @model_validator(mode="after")
    def unique_items(self):
        limit = get_settings().store.commerce.max_cart_units
        if len({item.plan_id for item in self.items}) != len(self.items) or sum(i.quantity for i in self.items) > limit:
            raise ValueError(f"Combine duplicate variants and limit the cart to {limit} units")
        return self


class Purchase(Basket, CheckoutIn):
    address: shipping.Address | None = None
    payment_method: Literal["rial", "wallet", "crypto", "cod", "free"]
    expected_amount: int = Field(ge=0, le=MAX_IRR, strict=True)
    quote_id: str = Field(min_length=64, max_length=64)
    guest_phone_proof: str | None = Field(default=None, max_length=128)
    cart_revision: int | None = Field(default=None, strict=True, ge=0)
    customer_note: str | None = Field(default=None, max_length=400)

    @field_validator("customer_note")
    @classmethod
    def normalize_note(cls, value: str | None) -> str | None:
        return (value.strip() or None) if value else None

    @model_validator(mode="after")
    def payable_method(self):
        if (self.expected_amount == 0) != (self.payment_method == "free"):
            raise ValueError("انتخاب روش پرداخت با مبلغ نهایی سازگار نیست")
        if self.grocery_request and self.cart_revision is not None:
            raise ValueError("سفارش خواربار از سبد ذخیره‌شده جداست")
        if self.delivery_quote and (self.cart_revision is not None or self.grocery_request):
            raise ValueError("استعلام ارسال باید در سبد مجزا پرداخت شود")
        return self


def _check_cod_eligibility(
    prefs,
    lines: list[dict],
    delivery: dict | None,
    location: shipping.LocationInput | None,
    merchandise_irr: int,
) -> tuple[bool, int]:
    """Return (eligible, cod_fee_irr) for COD against store prefs, cart contents, destination & method."""
    if not checkout.cod_allowed_by_store() or not prefs.cod.enabled or not delivery:
        return False, 0
    # Strict digital guard: never allow COD when any non-physical item is in the cart
    if any(row["fulfillment"] != "physical" for row in lines):
        return False, 0
    if merchandise_irr < prefs.cod.min_order_irr or merchandise_irr > prefs.cod.max_order_irr:
        return False, 0

    groups = delivery.get("groups") or {}
    for grp in groups.values():
        if grp.get("cod_allowed") is False:
            return False, 0
        if prefs.cod.eligible_shipping_methods and grp.get("method_id") not in prefs.cod.eligible_shipping_methods:
            return False, 0

    province = location.province if location else None
    city = location.city if location else None
    if prefs.cod.eligible_provinces:
        if not province:
            return False, 0
        prov_obj = locations.get_province(province)
        allowed = set()
        for p in prefs.cod.eligible_provinces:
            po = locations.get_province(p)
            allowed.add(normalize(po["name_fa"]) if po else normalize(p))
            if po:
                allowed.add(normalize(po["code"]))
        if normalize(prov_obj["name_fa"] if prov_obj else province) not in allowed and (
            not prov_obj or normalize(prov_obj["code"]) not in allowed
        ):
            return False, 0
    if prefs.cod.eligible_cities:
        if not city or normalize(city) not in {normalize(c) for c in prefs.cod.eligible_cities}:
            return False, 0

    fee = prefs.cod.fee_irr + shipping.round_tax(merchandise_irr, prefs.cod.fee_bps)
    return True, fee


async def price(session: AsyncSession, basket: Basket, *, lock: bool = False, user: User | None = None) -> dict:
    ids = [row.plan_id for row in basket.items]
    pick_request = await grocery.checkout_request(
        session, basket.grocery_request, user.id if user else None, ids, lock=lock,
    )
    picked_rows = {row["plan_id"]: row for row in (pick_request.proposal or [])} if pick_request else {}
    stmt = select(Plan, Product).join(Product).where(Plan.id.in_(ids)).order_by(Product.id, Plan.id)
    if lock:
        stmt = stmt.with_for_update()
    plans = {p.id: (p, product) for p, product in (await session.execute(stmt)).all()}
    industry_details = await industry.configurations(session, {product.id for _, product in plans.values()})
    delivery_quote = await industry.approved_delivery(
        session, basket.delivery_quote, user.id if user else None, basket.items,
        required=any(details.delivery_quote for details in industry_details.values()), lock=lock,
    )
    stock = await inventory.available_counts(session, ids)
    course_offers = await courses.offers(session, ids)
    campaign_pricing = campaigns.enabled()
    totals = {"rial": 0, "wallet": 0, "crypto": 0}
    lines = []
    for item in basket.items:
        pair = plans.get(item.plan_id)
        if not pair or not pair[0].is_active or not pair[1].is_active:
            raise HTTPException(409, "Variant unavailable")
        plan, product = pair
        course = course_offers.get(plan.id)
        if plan.fulfillment not in get_settings().store.commerce.fulfillments:
            raise HTTPException(409, "Variant unavailable")
        picked = picked_rows.get(plan.id)
        if picked:
            if item.quantity != 1 or plan.fulfillment != "physical" or item.customizations:
                raise HTTPException(409, "مقدار کالای آماده‌شده ثابت است")
        elif plan.fulfillment == "download":
            if not (plan.asset_id or course) or item.quantity != 1:
                raise HTTPException(409, "A download must be published and purchased once per cart")
        elif stock.get(plan.id, 0) < item.quantity:
            raise HTTPException(409, "Insufficient inventory")
        weight_g = plan.weight_g
        line_options = dict(plan.options or {})
        if picked:
            unit_irr = picked["amount_irr"]
            snapshot = None
            amounts = {"rial": unit_irr} if checkout.rial_enabled() else {}
            if "wallet" in get_settings().store.providers:
                amounts["wallet"] = unit_irr
            if picked["unit"] == "kg":
                weight_g = grocery.as_scaled(picked["quantity"])
            line_options["مقدار نهایی"] = f'{picked["quantity"]} {grocery.LABELS[picked["unit"]]}'
        else:
            amounts = checkout.quote(plan, cart_unit=True, allow_cart_discount=campaign_pricing).amounts
            surcharge, snapshot = industry.purchase(industry_details.get(product.id), plan, item.customizations)
            unit_irr = plan.price_irr + surcharge
            if surcharge or delivery_quote:
                amounts = {key: value + surcharge for key, value in amounts.items() if key != "crypto"}
        totals = {key: value + amounts[key] * item.quantity for key, value in totals.items() if key in amounts}
        lines.append(
            dict(
                plan_id=plan.id,
                product_id=product.id,
                product_name=product.name,
                plan_name=plan.name,
                sku=plan.sku or plan.id,
                barcode=plan.barcode,
                options=line_options,
                weight_g=weight_g,
                dimensions_mm=list(plan.dimensions_mm) if plan.dimensions_mm else None,
                quantity=item.quantity,
                fulfillment=plan.fulfillment,
                duration_days=(
                    course.access_days if course
                    else plan.duration_days if plan.fulfillment in {"account", "download"}
                    else plan.digital_access_days
                ),
                amount_irr=unit_irr,
                amounts=amounts,
                asset_id=plan.asset_id,
                **({"course_id": course.id} if course else {}),
            )
        )
        if snapshot:
            lines[-1]["_industry"] = snapshot
    irr = sum(r["amount_irr"] * r["quantity"] for r in lines)
    if not totals or not 0 < irr <= MAX_IRR:
        raise HTTPException(409, "No common payment method or cart exceeds checkout limit")
    has_physical = any(r["fulfillment"] == "physical" for r in lines)
    subtotal_irr = irr
    evaluation = campaigns.Evaluation(coupon="ineligible" if basket.coupon else None)
    if basket.coupon and not campaign_pricing:
        raise HTTPException(404, "کمپین‌های تخفیف فعال نیستند")
    if {"rial", "wallet"}.intersection(totals) or (has_physical and checkout.cod_allowed_by_store()):
        evaluation = await campaigns.evaluate(
            session, lines, {product.id: product.brand_id for _, product in plans.values()}, basket.coupon,
            user=user, lock=lock,
        )
    has_merchandise_discount = any(effect.merchandise for effect in evaluation.applied)
    if has_merchandise_discount:
        totals.pop("crypto", None)
        itr = iter(evaluation.units)
        for row in lines:
            row["net_irr"] = [next(itr).net for _ in range(row["quantity"])]
        irr = sum(unit.net for unit in evaluation.units)
        totals = {method: irr for method in totals}
    policy = await shipping.active_rules(session) if has_physical else None
    if lock and policy:
        await shipping.lock_selected_slots(session, basket.shipping_selection)
    delivery = await shipping.evaluate_shipping(
        session,
        lines,
        basket.destination,
        totals,
        policy=policy,
        location=basket.location,
        shipping_selection=basket.shipping_selection,
        shipping_method=(delivery_quote.method_id if delivery_quote and delivery_quote.method_id != "zone-default"
                         else basket.shipping_method),
    )
    merchandise_irr = irr
    prefs = await preferences(session) if delivery else None
    if delivery:
        if delivery_quote:
            industry.delivery_fees(delivery_quote, delivery, totals, basket.location)
        industry.production_schedule(lines, delivery, final=lock)
        if pick_request:
            delivery["guest"] = False
            service_day = grocery.delivery_day(delivery, require_slot=lock)
            hold_valid = await grocery.hold_valid(session, pick_request, service_day, lock=lock)
            if lock and not hold_valid:
                raise HTTPException(409, "موجودی بسته برای تاریخ تحویل معتبر نیست")
            delivery["grocery_available"] = hold_valid
        delivery["mobile_guest_checkout"] = bool(
            prefs.auth.mobile_guest_checkout
            and get_settings().sms_enabled
            and "sms" in get_settings().store.features
        )
    if delivery and basket.destination:
        if delivery["irr"] > MAX_IRR:
            raise HTTPException(409, "Total exceeds checkout limit")
        campaigns.apply_freight(evaluation, lines, delivery, totals)
        if any(effect.freight for effect in evaluation.applied):
            totals.pop("crypto", None)
        irr += delivery["irr"]
        tax_irr = sum(shipping.line_tax(r, "rial", delivery["tax_bps"], fallback="amount_irr")
                      for r in lines if r["fulfillment"] == "physical")
        irr += tax_irr
    if not delivery or basket.destination:
        if "rial" in totals and not checkout.rial_amount_allowed(totals["rial"]):
            del totals["rial"]
        if totals.get("crypto", 0) > MAX_USDT_CENTS:
            del totals["crypto"]
        if totals.get("wallet") == 0:
            del totals["wallet"]
        if irr == 0 and has_merchandise_discount:
            totals = {"free": 0}
            if delivery:
                delivery["fees"]["free"] = 0
                delivery["taxes"]["free"] = 0

        # Evaluate COD eligibility on physical-only IRR carts
        if prefs is None:
            prefs = await preferences(session)
        if delivery and basket.destination and "free" not in totals:
            cod_ok, cod_fee = _check_cod_eligibility(
                prefs, lines, delivery, basket.location, merchandise_irr
            )
            if cod_ok and 0 < irr + cod_fee <= MAX_IRR:
                totals["cod"] = irr + cod_fee
                for row in lines:
                    row["amounts"]["cod"] = row["amount_irr"]
                delivery["fees"]["cod"] = delivery["irr"]
                delivery["taxes"]["cod"] = tax_irr
                delivery["cod_fee"] = cod_fee
                delivery["cod_allow_guests"] = prefs.cod.allow_guests
            else:
                delivery["cod_fee"] = 0

        if not totals or irr > MAX_IRR:
            raise HTTPException(409, "Total exceeds checkout limit")
        if delivery:
            for key in ("fees", "taxes"):
                delivery[key] = {method: delivery[key][method] for method in totals}
            if not ({"rial", "crypto", "cod", "free"} & totals.keys()):
                delivery["guest"] = False

    offers = [effect.public() for effect in evaluation.applied]
    discounts = {"merchandise_irr": subtotal_irr - merchandise_irr,
                 "freight_irr": sum(offer["freight_irr"] for offer in offers)}
    quote_parts = [lines, totals, delivery, offers, evaluation.coupon]
    if pick_request:
        quote_parts.append([pick_request.id, pick_request.revision])
    canonical = json.dumps(quote_parts, sort_keys=True, separators=(",", ":"))
    return {
        "items": lines,
        "amounts": totals,
        "shipping": delivery,
        "subtotal_irr": subtotal_irr,
        "discounts": discounts,
        "promotions": offers,
        "coupon_status": evaluation.coupon,
        "quote_id": hashlib.sha256(canonical.encode()).hexdigest(),
        **({"_applied": evaluation.applied, "_grocery_request": pick_request,
            "_delivery_quote": delivery_quote} if lock else {}),
    }


async def begin_attempt(session: AsyncSession, order: Order, user: User, payment_id: str) -> Payment:
    method = order.payment_method
    amount = int(order.amount_usdt * 100) if order.currency == "USDT" else order.amount_irr
    payment = Payment(
        id=payment_id,
        order_id=order.id,
        user_id=user.id,
        gateway=method,
        amount=amount,
        currency=order.currency,
        kind="order",
        status="pending",
    )
    session.add(payment)
    await session.flush()
    if method == "free":
        return payment
    if method == "wallet":
        try:
            await wallet.debit(session, user, amount, kind="purchase", reference=order.id, description="Cart")
        except wallet.InsufficientBalance as exc:
            raise HTTPException(400, "Insufficient balance") from exc
        return payment
    if method == "cod":
        payment.status = "cod_pending"
        payment.payload = {"cod": True}
        return payment
    try:
        init = await payments.create_payment(payment, order, None, order.product_label or "")
    except payments.PaymentError:
        payment.status = "failed"
    else:
        payment.authority, payment.payment_url, payment.payload = init.authority, init.payment_url, init.payload
    return payment


async def reserve(
    session: AsyncSession,
    user: User,
    request: Purchase,
    payment_id: str,
    guest_token: str | None = None,
    *,
    verified_guest_phone: str | None = None,
) -> tuple[Order, Payment]:
    quote = await price(session, request, lock=True, user=user if not guest_token else None)
    method = request.payment_method
    if quote["quote_id"] != request.quote_id or quote["amounts"].get(method) != request.expected_amount:
        raise HTTPException(409, "Quote changed")
    if request.coupon and quote["coupon_status"] != "applied":
        raise HTTPException(409, "کد تخفیف برای این سبد معتبر نیست")
    settings = get_settings()
    prefs = await preferences(session)
    delivery = quote["shipping"]
    pick_request = quote["_grocery_request"]
    delivery_quote = quote["_delivery_quote"]
    if bool(request.address) != bool(delivery):
        raise HTTPException(422, "A delivery address is required only for physical goods")
    if guest_token and (not delivery or not delivery["guest"] or method == "wallet"):
        raise HTTPException(403, "This checkout requires an account")
    if guest_token and any(row.get("course_id") for row in quote["items"]):
        raise HTTPException(403, "خرید دوره به حساب کاربری نیاز دارد")

    # Validate COD customer eligibility strictly server-side
    if method == "cod":
        if not delivery or any(row["fulfillment"] != "physical" for row in quote["items"]):
            raise HTTPException(422, "پرداخت در محل فقط برای سفارش‌های تماماً فیزیکی فعال است")
        if guest_token:
            if not prefs.cod.allow_guests:
                raise HTTPException(403, "پرداخت در محل نیازمند ورود به حساب کاربری است")
            if prefs.cod.require_verified_phone and not verified_guest_phone:
                raise HTTPException(403, "برای پرداخت در محل تأیید شماره موبایل الزامی است")
            if verified_guest_phone:
                existing_phone_user = await session.scalar(
                    select(User).where(User.phone == verified_guest_phone).with_for_update()
                )
                if (
                    existing_phone_user
                    and prefs.cod.block_after_failed_deliveries > 0
                    and existing_phone_user.failed_cod_count >= prefs.cod.block_after_failed_deliveries
                    and "cod_trusted" not in (existing_phone_user.tags or [])
                ):
                    raise HTTPException(403, "پرداخت در محل برای این شماره موبایل غیرفعال شده است")
                guest_open_cod = await session.scalar(
                    select(func.count(Payment.id))
                    .join(User, User.id == Payment.user_id)
                    .where(
                        User.phone == verified_guest_phone,
                        Payment.gateway == "cod",
                        Payment.status == "cod_pending",
                    )
                )
                if (guest_open_cod or 0) >= prefs.cod.max_open_cod_orders:
                    raise HTTPException(409, "تعداد سفارش‌های پرداخت در محل باز به حد مجاز رسیده است")
        else:
            locked_buyer = await session.get(User, user.id, with_for_update=True, populate_existing=True)
            if locked_buyer is not None:
                user = locked_buyer
            if prefs.cod.require_verified_phone and not user.phone_verified:
                raise HTTPException(403, "برای پرداخت در محل ابتدا شماره موبایل خود را تأیید کنید")
            if (
                prefs.cod.block_after_failed_deliveries > 0
                and user.failed_cod_count >= prefs.cod.block_after_failed_deliveries
                and "cod_trusted" not in (user.tags or [])
            ):
                raise HTTPException(403, "پرداخت در محل برای حساب شما غیرفعال شده است")
            open_cod = await session.scalar(
                select(func.count(Payment.id)).where(
                    Payment.user_id == user.id,
                    Payment.gateway == "cod",
                    Payment.status == "cod_pending",
                )
            )
            if (open_cod or 0) >= prefs.cod.max_open_cod_orders:
                raise HTTPException(409, "تعداد سفارش‌های پرداخت در محل باز به حد مجاز رسیده است")

    normalized_address = None
    if delivery and request.address:
        addr_rules = prefs.address_rules
        postal_status = "unverified"
        try:
            normalized_address = shipping.validate_address_for_zone(
                request.address,
                delivery["zone"],
                require_postal=addr_rules.require_postal_code,
                allow_po_box=addr_rules.allow_po_box_postal,
                require_building_number=addr_rules.require_building_number,
                require_national_id=addr_rules.require_national_id,
                postal_verification_status=postal_status,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

        if delivery_quote and industry.location_model(
            normalized_address.get("region"), normalized_address.get("city"), normalized_address.get("postal"),
        ) != vault.decrypt_item(delivery_quote.encrypted_location)["location"]:
            raise HTTPException(409, "نشانی باید با استعلام تأییدشده یکسان باشد")
        if pick_request:
            location = request.location
            if not delivery.get("groups") or not location or not all(
                normalize(str(getattr(location, key) or "").strip())
                == normalize(str(normalized_address.get(field) or "").strip())
                for key, field in (("province", "region"), ("city", "city"), ("postal", "postal"))
            ):
                raise HTTPException(422, "نشانی سفارش با ناحیهٔ قیمت‌گذاری هم‌خوان نیست")

        # Require email OR verified mobile for guest delivery recovery
        if not normalized_address.get("email") and not verified_guest_phone:
            if not (user.email or (user.phone_verified and not guest_token)):
                raise HTTPException(
                    422, "برای پیگیری سفارش، ایمیل یا شماره موبایل تأییدشده الزامی است"
                )

        if (
            delivery["zone"].startswith("IR")
            and normalized_address.get("postal")
            and addr_rules.authoritative_postal_check != "off"
        ):
            adapter = await postal_verification.resolve_adapter(session)
            check = await adapter.verify(
                normalized_address["postal"],
                expected_province=normalized_address.get("region"),
                expected_city=normalized_address.get("city"),
            )
            normalized_address["postal_verification_status"] = check.status
            if addr_rules.authoritative_postal_check == "required" and check.status != "verified":
                raise HTTPException(422, check.message)

    items = quote["items"]
    count = sum(row["quantity"] for row in items)
    cod_fee_irr = int(delivery.get("cod_fee") or 0) if (delivery and method == "cod") else 0
    order = Order(
        shipment=(
            shipping.snapshot(
                request.address,
                delivery,
                guest_token,
                normalized_details=normalized_address,
                cod_fee_irr=cod_fee_irr,
            )
            if delivery
            else None
        ),
        user_id=user.id,
        is_cart=True,
        lines=[],
        plan_id=items[0]["plan_id"],
        product_label=items[0]["product_name"],
        plan_label=f"{count} items" if settings.store.english else f"{count} کالا",
        payment_method=method,
        currency="USDT" if method == "crypto" else "IRR",
        amount_irr=quote["subtotal_irr"] - quote["discounts"]["merchandise_irr"],
        discount_irr=quote["discounts"]["merchandise_irr"],
        encrypted_customer_note=vault.encrypt_item({"note": request.customer_note}) if request.customer_note else None,
        amount_usdt=Decimal(quote["amounts"].get("crypto", 0)) / 100,
        payment_deadline=(
            None
            if method == "cod"
            else datetime.now(UTC) + timedelta(seconds=settings.reservation_ttl_seconds)
        ),
    )
    session.add(order)
    await session.flush()
    if delivery_quote:
        delivery_quote.order_id = order.id
    if pick_request:
        if order.payment_deadline:
            order.payment_deadline = min(order.payment_deadline, pick_request.expires_at.replace(tzinfo=UTC))
        await grocery.transition(
            session, pick_request, pick_request.revision, order_id=order.id, state="ordered",
        )
    costs = dict(
        (
            await session.execute(
                select(Plan.id, Plan.cost_irr).where(Plan.id.in_([item["plan_id"] for item in items]))
            )
        ).all()
    )
    now = datetime.now(UTC)
    for row in items:
        units = []
        if not pick_request and row["fulfillment"] != "download":
            units = await inventory.reserve_items(
                session,
                row["plan_id"],
                order.id,
                row["quantity"],
                order.payment_deadline or (now + timedelta(minutes=15)),
            )
            if len(units) != row["quantity"]:
                raise HTTPException(409, "Insufficient inventory")
        for index in range(row["quantity"]):
            line_kwargs = {
                k: v
                for k, v in row.items()
                if k in {
                    "plan_id", "sku", "barcode", "options", "product_name", "plan_name",
                    "duration_days", "amount_irr", "fulfillment", "asset_id", "course_id", "shipment_group",
                }
            }
            gross_irr = line_kwargs.pop("amount_irr")
            net_irr = row["net_irr"][index] if "net_irr" in row else gross_irr
            line = OrderLine(
                position=len(order.lines) + 1,
                currency=order.currency,
                amount=row["amounts"][method] if method == "crypto" else net_irr,
                amount_irr=net_irr,
                campaign_discount_irr=gross_irr - net_irr,
                status="processing" if method == "cod" else "pending_payment",
                **line_kwargs,
            )
            line.cost_irr = None if pick_request else costs[row["plan_id"]]
            if units:
                line.inventory_item_id = units[index].id
                if units[index].unit_cost_irr is not None:
                    line.cost_irr = units[index].unit_cost_irr
                if method == "cod":
                    units[index].status = "sold"
                    units[index].sold_at = now
                    units[index].reserved_until = None
            industry.apply_snapshot(line, row.get("_industry"), units[index] if units else None)
            order.lines.append(line)
    if delivery:
        shipping.allocate(order, delivery)
    if method == "cod":
        order.status = "processing"
    if order.currency == "IRR" and order.amount_irr != request.expected_amount:
        raise HTTPException(409, "Quote changed")
    if method != "crypto":
        campaigns.record(session, order.id, quote["_applied"])
    await session.flush()
    payment = await begin_attempt(session, order, user, payment_id)

    # Enqueue order placed notification
    if method == "cod":
        notifications.enqueue(
            session,
            "order_placed",
            {
                "order_id": order.id,
                "product_name": order.product_label,
                "plan_name": order.plan_label,
                "amount_irr": order.amount_irr,
                "payment_method": "پرداخت در محل",
            },
            user_id=user.id if not guest_token else None,
            email=(normalized_address or {}).get("email") or user.email,
            phone=(normalized_address or {}).get("phone") or user.phone,
            dedupe_key=f"order_placed:{order.id}",
        )
    return order, payment


async def allocations(session: AsyncSession, order: Order) -> dict[str, InventoryItem]:
    units = await session.scalars(
        select(InventoryItem)
        .where(InventoryItem.order_id == order.id)
        .order_by(InventoryItem.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return {u.id: u for u in units}


async def release(session: AsyncSession, order: Order, status: str) -> None:
    await grocery.release_order(session, order)
    for unit in (await allocations(session, order)).values():
        if unit.status == "reserved":
            await inventory.release_item(session, unit)
    for line in order.lines:
        line.status = status
    if status in campaigns.INACTIVE_ORDERS:
        await campaigns.release(session, order.id)


async def deliver(session: AsyncSession, order: Order, payment: Payment, now: datetime) -> bool:
    units = await allocations(session, order)
    pick_request = await grocery.for_order(session, order.id, lock=True)
    if pick_request and (
        pick_request.state != "ordered" or pick_request.expires_at.replace(tzinfo=UTC) <= now
        or (order.payment_deadline and order.payment_deadline.replace(tzinfo=UTC) <= now)
        or not await grocery.hold_valid(
            session, pick_request,
            grocery.delivery_day(order.shipment.shipping_snapshot or {}, require_slot=False), lock=True,
        )
    ):
        return False
    assigned = [] if pick_request else [line.inventory_item_id for line in order.lines if line.fulfillment != "download"]
    if (
        not order.lines
        or len(set(assigned)) != len(assigned)
        or set(assigned) != set(units)
        or sum(line.amount for line in order.lines) != payment.amount
    ):
        return False
    for line in order.lines:
        if line.currency != payment.currency or line.status != "pending_payment":
            return False
        if pick_request:
            if line.fulfillment != "physical" or line.inventory_item_id:
                return False
            continue
        if line.fulfillment == "download":
            if not (line.asset_id or line.course_id):
                return False
            continue
        unit = units[line.inventory_item_id]
        if (
            unit.plan_id != line.plan_id
            or unit.status != "reserved"
            or (unit.expires_on is not None and unit.expires_on < industry.today())
            or not unit.reserved_until
            or unit.reserved_until.replace(tzinfo=UTC) <= now
        ):
            return False
    for line in order.lines:
        if line.fulfillment == "physical":
            line.status = "processing"
        else:
            line.status, line.delivered_at = "delivered", now
        if line.duration_days:
            line.expires_at = now + timedelta(days=line.duration_days)
        if line.inventory_item_id:
            unit = units[line.inventory_item_id]
            unit.status, unit.sold_at, unit.reserved_until = "sold", now, None
            unit.warranty_until = line.expires_at
    return True
