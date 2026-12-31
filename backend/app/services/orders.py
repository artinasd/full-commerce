from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import InventoryItem, Order, OrderLine, Payment, Plan, Product, User
from app.services import (
    cart,
    checkout,
    inventory,
    notifications,
    payments,
    promos,
    referral,
    retention,
    shipping,
    vault,
    wallet,
)
from app.services.wallet import InsufficientBalance


class OutOfStock(Exception):
    pass


class OrderError(Exception):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def payment_deadline(order: Order) -> datetime:
    return _as_utc(order.payment_deadline) or _as_utc(order.created_at) + timedelta(
        seconds=get_settings().reservation_ttl_seconds
    )


async def create_order(
    session: AsyncSession,
    user: User,
    plan: Plan,
    payment_method: str,
    *,
    renewal_of_order_id: str | None = None,
    promo_code: str | None = None,
    payment_id: str | None = None,
    expected_amount: int | None = None,
    expected_duration_days: int | None = None,
) -> tuple[Order, Payment | None]:
    settings = get_settings()
    product = await session.get(Product, plan.product_id)
    if not product or not product.is_active or not plan.is_active:
        raise OrderError("این پلن در حال حاضر فعال نیست")

    if plan.fulfillment != "account" or "account" not in settings.store.commerce.fulfillments:
        raise OrderError("Use cart checkout for this product")
    if renewal_of_order_id and "renewals" not in settings.store.features:
        raise OrderError("Renewals are disabled")
    if promo_code and "promotions" not in settings.store.features:
        raise OrderError("Promotions are disabled")
    renewal_source: Order | None = None
    if renewal_of_order_id:
        renewal_source = await session.get(Order, renewal_of_order_id)
        if renewal_source is None or renewal_source.user_id != user.id:
            raise OrderError("سفارش قابل تمدید پیدا نشد")
        if renewal_source.is_cart or renewal_source.status != "delivered":
            raise OrderError("فقط سفارش‌های تحویل‌شده قابل تمدید هستند")
        seen = set()
        while renewal_source.renewal_of_order_id:
            if renewal_source.id in seen:
                raise OrderError("سفارش قابل تمدید پیدا نشد")
            seen.add(renewal_source.id)
            renewal_source = await session.get(Order, renewal_source.renewal_of_order_id)
            if (
                not renewal_source
                or renewal_source.user_id != user.id
                or renewal_source.status != "delivered"
            ):
                raise OrderError("سفارش قابل تمدید پیدا نشد")
            renewal_of_order_id = renewal_source.id
        if payment_method == "wallet":
            renewal_source = await _lock_order(session, renewal_source.id)
        if renewal_source.plan_id != plan.id:
            raise OrderError("پلن تمدید باید با سفارش قبلی یکسان باشد")

    discount_irr = 0
    applied_promo_code: str | None = None
    applied_promo_id: str | None = None
    final_price_irr = plan.price_irr
    if promo_code:
        try:
            promo_obj, discount_irr, final_price_irr = await promos.validate_promo(session, promo_code, plan)
        except promos.PromoError as exc:
            raise OrderError(str(exc)) from exc
        applied_promo_code = promo_obj.code
        applied_promo_id = promo_obj.id

    quote = checkout.quote(plan, final_price_irr)
    if payment_method not in quote.amounts:
        raise OrderError("روش پرداخت یا مبلغ این سفارش در دسترس نیست")
    amount = quote.amounts[payment_method]
    if (expected_amount is not None and expected_amount != amount) or (
        expected_duration_days is not None and expected_duration_days != plan.duration_days
    ):
        raise OrderError("قیمت یا مدت پلن تغییر کرده است. صفحه را تازه‌سازی کنید")
    currency = "USDT" if payment_method == "crypto" else "IRR"
    order = Order(
        lines=[], shipment=None,
        user_id=user.id,
        plan_id=plan.id,
        payment_method=payment_method,
        currency=currency,
        amount_irr=final_price_irr,
        amount_usdt=Decimal(checkout.usdt_cents(plan, final_price_irr)) / 100,
        duration_days=plan.duration_days,
        product_label=product.name,
        plan_label=plan.name,
        payment_deadline=_now() + timedelta(seconds=settings.reservation_ttl_seconds),
        discount_irr=discount_irr,
        promo_code=applied_promo_code,
        status="pending_payment",
        renewal_of_order_id=renewal_of_order_id,
    )
    session.add(order)
    await session.flush()

    if applied_promo_id is not None:
        try:
            await promos.consume_promo(session, applied_promo_id)
        except promos.PromoError as exc:
            raise OrderError(str(exc)) from exc

    if renewal_source is not None:
        order.inventory_item_id = renewal_source.inventory_item_id
    else:
        item = await inventory.reserve_item(session, plan.id, order.id, settings.reservation_ttl_seconds)
        if item is None:
            raise OutOfStock()
        order.inventory_item_id = item.id

    order.lines.append(OrderLine(
        position=1, plan_id=plan.id, product_name=product.name, plan_name=plan.name, sku=plan.sku or plan.id,
        barcode=plan.barcode, options=dict(plan.options or {}),
        fulfillment="account", duration_days=order.duration_days, amount=amount, amount_irr=final_price_irr,
        currency=currency, status=order.status, inventory_item_id=order.inventory_item_id, cost_irr=plan.cost_irr,
    ))
    payment = Payment(
        id=payment_id,
        order_id=order.id,
        user_id=user.id,
        gateway=payment_method,
        kind="order",
        amount=amount,
        currency=currency,
        status="pending",
    )
    session.add(payment)
    await session.flush()
    if payment_method == "wallet":
        try:
            await wallet.debit(
                session, user, amount, kind="purchase", reference=order.id, description=f"خرید {plan.name}"
            )
        except InsufficientBalance as exc:
            raise OrderError("موجودی کیف پول کافی نیست") from exc
        await mark_paid(session, payment, reference="wallet")
        return order, payment

    init = await payments.create_payment(payment, order, plan, product.name)
    payment.authority = init.authority
    payment.payment_url = init.payment_url
    payment.payload = init.payload
    await session.commit()
    return order, payment


async def _locked(session: AsyncSession, model, key: str):
    return await session.scalar(
        select(model).where(model.id == key).with_for_update().execution_options(populate_existing=True)
    )


async def _lock_order(session: AsyncSession, order_id: str):
    # SQLite ignores FOR UPDATE. Acquire the write lock before reading any state.
    if session.get_bind().dialect.name == "sqlite":
        await session.execute(update(Order).where(Order.id == order_id).values(status=Order.status))
    return await _locked(session, Order, order_id)


class SettlementConflict(Exception):
    pass


async def mark_paid(
    session: AsyncSession, payment: Payment, *, reference: str | None = None, settlement_id: str | None = None
) -> Payment:
    """Lock order first, then claim the payment once, then lock its allocation."""
    await session.flush()
    order = await _lock_order(session, payment.order_id) if payment.order_id else None
    claimed = await session.scalar(
        update(Payment)
        .where(
            Payment.id == payment.id,
            Payment.status.in_(("pending", "expired", "failed")),
            Payment.verified_at.is_(None),
        )
        .values(status="paid", verified_at=_now(), settlement_id=settlement_id)
        .returning(Payment.id)
        .execution_options(synchronize_session=False)
    )
    await session.refresh(payment)
    if not claimed:
        if payment.status != "paid" or (settlement_id and payment.settlement_id != settlement_id):
            raise SettlementConflict()
        return payment
    settings = get_settings()
    if reference:
        payment.payload = {**(payment.payload or {}), "reference": reference}
    if settlement_id:
        field = "tx_hash" if payment.gateway == "crypto" else "ref_id"
        payment.payload = {**(payment.payload or {}), field: settlement_id}

    if payment.kind == "topup":
        user = await session.get(User, payment.user_id)
        if not user or payment.currency != "IRR" or payment.gateway != "rial" or payment.amount <= 0:
            raise SettlementConflict()
        try:
            await wallet.credit(
                session, user, payment.amount, kind="topup", reference=payment.id, description="شارژ کیف پول"
            )
        except wallet.BalanceLimit:
            # A concurrent credit can exhaust headroom after the bank request.
            # Preserve the verified transfer and reference for reconciliation.
            payment.status = "payment_review"
            payment.payload = {**payment.payload, "reason": "wallet_limit"}
        await session.commit()
        return payment

    if not order or order.paid_at or order.status in {"delivered", "paid", "refunded", "partially_refunded"}:
        raise SettlementConflict()
    plan = await session.get(Plan, order.plan_id)
    product = await session.get(Product, plan.product_id) if plan else None
    duration_days = order.duration_days or (plan.duration_days if plan else 0)
    original = await _locked(session, Order, order.renewal_of_order_id) if order.renewal_of_order_id else None
    owner = original if order.renewal_of_order_id else order
    item = (
        await _locked(session, InventoryItem, owner.inventory_item_id)
        if owner and owner.inventory_item_id
        else None
    )
    now = _now()
    deadline = payment_deadline(order)
    expected = int(order.amount_usdt * 100) if order.currency == "USDT" else order.amount_irr
    complimentary = order.is_cart and order.discount_irr > 0 and payment.gateway == "free" and order.currency == "IRR"
    valid = (
        order.status == "pending_payment"
        and (not deadline or deadline > now)
        and payment.gateway == order.payment_method
        and payment.user_id == order.user_id
        and payment.currency == order.currency
        and payment.amount == expected
        and (expected == 0 and complimentary if payment.gateway == "free" else expected > 0)
    )
    if order.is_cart:
        order.paid_at = now
        if not valid or not await cart.deliver(session, order, payment, now):
            if payment.gateway in {"wallet", "free"}:
                raise OrderError("Cart allocation expired")
            await cart.release(session, order, "payment_review")
            order.status = "payment_review"
        else:
            shipping.summarize(order, now)
            if payment.amount > 0:
                await referral.reward_referrer(session, order)
            await retention.on_order_settled(session, order, now)
            if order.shipment:
                shipping.notify(session, order, "paid")
                await session.commit()
                return payment
            buyer = await session.get(User, order.user_id)
            notifications.enqueue(
                session, "order_paid",
                {"order_id": order.id, "product_name": order.product_label, "plan_name": order.plan_label},
                user_id=order.user_id, email=buyer.email if buyer else None,
            )
        await session.commit()
        return payment
    valid = (
        valid and duration_days > 0
        and item
        and item.plan_id == order.plan_id
        and item.order_id == owner.id
    )
    if order.renewal_of_order_id:
        valid = (
            valid
            and original.status == "delivered"
            and original.user_id == order.user_id
            and item.status == "sold"
        )
    else:
        valid = (
            valid and item.status == "reserved" and item.reserved_until and _as_utc(item.reserved_until) > now
        )

    order.paid_at = now
    if not valid:
        if payment.gateway == "wallet":
            # No external funds have moved. Roll back the local debit with the request.
            raise OrderError("تحویل سفارش ممکن نیست، موجودی کیف پول تغییر نکرد")
        # Keep verified funds visible for manual fulfillment or refund. Never take another allocation.
        if not order.renewal_of_order_id and item and item.order_id == order.id and item.status == "reserved":
            await inventory.release_item(session, item)
        order.status = "payment_review"
        for line in order.lines:
            line.status = order.status
        await session.commit()
        return payment

    if original:
        original.expires_at = max(_as_utc(original.expires_at) or now, now) + timedelta(days=duration_days)
        original.renewal_reminder_sent_at = None
        for line in original.lines:
            line.expires_at = original.expires_at
        order.inventory_item_id = item.id
        order.expires_at = original.expires_at
    else:
        item.status = "sold"
        item.sold_at = now
        item.reserved_until = None
        order.expires_at = now + timedelta(days=duration_days)
    item.warranty_until = order.expires_at
    order.status = "delivered"
    order.delivered_at = now
    for line in order.lines:
        line.delivered_at, line.expires_at = now, order.expires_at
        line.status, line.inventory_item_id = order.status, item.id

    await referral.reward_referrer(session, order)
    await retention.on_order_settled(session, order, now)

    buyer = await session.get(User, order.user_id)
    buyer_email = buyer.email if buyer else None
    expires_label = order.expires_at.astimezone(ZoneInfo(settings.store.timezone)).strftime("%Y-%m-%d") if order.expires_at else ""
    if order.renewal_of_order_id:
        notifications.enqueue(
            session,
            "renewal_confirmed",
            {
                "order_id": order.id,
                "product_name": order.product_label or (product.name if product else ""),
                "plan_name": order.plan_label or (plan.name if plan else ""),
                "expires_at": expires_label,
            },
            user_id=order.user_id,
            email=buyer_email,
        )
    else:
        notifications.enqueue(
            session,
            "order_paid",
            {
                "order_id": order.id,
                "product_name": order.product_label or (product.name if product else ""),
                "plan_name": order.plan_label or (plan.name if plan else ""),
            },
            user_id=order.user_id,
            email=buyer_email,
        )

    if "telegram" in settings.store.features and settings.telegram_live_feed_chat_id:
        notifications.enqueue(
            session,
            "live_order_feed",
            {
                "chat_id": settings.telegram_live_feed_chat_id,
                "product_name": order.product_label or (product.name if product else ""),
                "plan_name": order.plan_label or (plan.name if plan else ""),
                "is_renewal": bool(order.renewal_of_order_id),
            },
        )
    if "telegram" in settings.store.features and settings.telegram_admin_chat_id:
        notifications.enqueue(
            session,
            "admin_new_order",
            {
                "order_id": order.id,
                "product_name": order.product_label or (product.name if product else ""),
                "plan_name": order.plan_label or (plan.name if plan else ""),
                "amount_irr": order.amount_irr,
            },
            telegram_id=int(settings.telegram_admin_chat_id),
        )
    await session.commit()
    return payment


async def _close_pending(session: AsyncSession, order: Order, status: str) -> None:
    order.status = status
    order.cancelled_at = _now()
    await session.execute(
        update(Payment)
        .where(Payment.order_id == order.id, Payment.status == "pending")
        .values(status="expired")
    )
    if order.is_cart:
        await cart.release(session, order, status)
        return
    for line in order.lines:
        line.status = status
    if order.inventory_item_id and not order.renewal_of_order_id:
        item = await _locked(session, InventoryItem, order.inventory_item_id)
        if item and item.status == "reserved" and item.order_id == order.id:
            await inventory.release_item(session, item)
    await promos.release_promo(session, order.promo_code)


async def cancel_order(session: AsyncSession, user: User, order_id: str) -> Order:
    order = await _lock_order(session, order_id)
    if not order or order.user_id != user.id:
        raise OrderError("سفارش پیدا نشد")
    if order.status != "pending_payment":
        raise OrderError("این سفارش قابل لغو نیست")
    await _close_pending(session, order, "cancelled")
    await session.commit()
    return order


async def release_expired(session: AsyncSession) -> int:
    now = _now()
    legacy_cutoff = now - timedelta(seconds=get_settings().reservation_ttl_seconds)
    ids = list(
        await session.scalars(
            select(Order.id)
            .outerjoin(InventoryItem, InventoryItem.id == Order.inventory_item_id)
            .where(
                Order.status == "pending_payment",
                or_(
                    Order.payment_deadline <= now,
                    and_(Order.payment_deadline.is_(None), Order.created_at <= legacy_cutoff),
                    and_(InventoryItem.order_id == Order.id, InventoryItem.reserved_until <= now),
                ),
            )
            .order_by(Order.id)
        )
    )
    released = 0
    for order_id in ids:
        order = await _lock_order(session, order_id)
        if order and order.status == "pending_payment":
            await _close_pending(session, order, "expired")
            released += 1
    if ids:
        await session.commit()
    return released


async def get_owned_order(session: AsyncSession, user: User, order_id: str) -> Order:
    order = await session.get(Order, order_id)
    if order is None or order.user_id != user.id:
        raise OrderError("سفارش پیدا نشد")
    return order


async def get_credentials(session: AsyncSession, user: User, order_id: str) -> dict:
    order = await get_owned_order(session, user, order_id)
    if order.status != "delivered" or not order.inventory_item_id:
        raise OrderError("این سفارش هنوز تحویل نشده است")
    item = await session.get(InventoryItem, order.inventory_item_id)
    if (
        item is None
        or item.status != "sold"
        or item.order_id not in {order.id, order.renewal_of_order_id}
        or not item.order_id
    ):
        raise OrderError("اکانت مربوط به این سفارش پیدا نشد")
    payload = vault.decrypt_item(item.encrypted_payload)
    return {
        "email": payload.get("email", ""),
        "password": payload.get("password", ""),
        "notes": payload.get("notes"),
        "warranty_until": order.expires_at,
    }


async def renew_reminders(session: AsyncSession) -> int:
    if "renewals" not in get_settings().store.features or "account" not in get_settings().store.commerce.fulfillments:
        return 0
    settings = get_settings()
    now = _now()
    horizon = now + timedelta(days=settings.renewal_reminder_days)
    rows = (
        (
            await session.execute(
                select(Order)
                .where(
                    Order.status == "delivered",
                    Order.renewal_of_order_id.is_(None),
                    Order.expires_at.is_not(None),
                    Order.expires_at <= horizon,
                    Order.expires_at > now,
                    Order.renewal_reminder_sent_at.is_(None),
                )
                .limit(100)
            )
        )
        .scalars()
        .all()
    )
    count = 0
    for order in rows:
        plan = await session.get(Plan, order.plan_id)
        product = await session.get(Product, plan.product_id) if plan else None
        buyer = await session.get(User, order.user_id)
        expires_at = _as_utc(order.expires_at)
        days_left = max(0, (expires_at - now).days) if expires_at else 0
        notifications.enqueue(
            session,
            "renewal_reminder",
            {
                "order_id": order.id,
                "product_name": order.product_label or (product.name if product else ""),
                "plan_name": order.plan_label or (plan.name if plan else ""),
                "expires_at": expires_at.astimezone(ZoneInfo(settings.store.timezone)).strftime("%Y-%m-%d") if expires_at else "",
                "days_left": days_left,
                "renew_url": f"{settings.frontend_url}/orders/{order.id}",
            },
            user_id=order.user_id,
            email=buyer.email if buyer else None,
        )
        order.renewal_reminder_sent_at = now
        count += 1
    if count:
        await session.commit()
    return count


async def process_auto_renewals(session: AsyncSession) -> int:
    store = get_settings().store
    if "renewals" not in store.features or "account" not in store.commerce.fulfillments or "wallet" not in store.providers:
        return 0
    now = _now()
    horizon = now + timedelta(hours=24)
    eligible = (
        Order.status == "delivered",
        Order.renewal_of_order_id.is_(None),
        Order.auto_renew.is_(True),
        Order.expires_at <= horizon,
        Order.expires_at > now,
    )
    ids = list(await session.scalars(select(Order.id).where(*eligible).order_by(Order.expires_at).limit(50)))
    renewed = 0
    for order_id in ids:
        try:
            # Recheck the period after taking the lock. A different worker may have renewed it.
            order = await _lock_order(session, order_id)
            if not order or not await session.scalar(select(Order.id).where(Order.id == order_id, *eligible)):
                await session.rollback()
                continue
            user = await session.get(User, order.user_id)
            plan = await session.get(Plan, order.plan_id)
            if not user or not user.is_active or not plan or user.wallet_balance < plan.price_irr:
                await session.rollback()
                continue
            await create_order(session, user, plan, "wallet", renewal_of_order_id=order.id)
            renewed += 1
        except OrderError:
            await session.rollback()
    return renewed
