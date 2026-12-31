from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from sqlalchemy import String, and_, cast, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.config import get_settings
from app.models import Notification, Order, User
from app.models.baskets import CustomerCart
from app.models.retention import RetentionAccount, RetentionAward
from app.services import notifications, retention

RECOVERY = "abandoned_checkout_reminder"
REENGAGE = "customer_reengagement"


def abandoned(order: Order) -> bool:
    return order.is_cart and order.status == "expired" and order.paid_at is None and bool(order.cancelled_at)


def consent_channels(user: User, account: RetentionAccount) -> tuple[bool, bool]:
    settings = get_settings()
    return (bool(account.email_consent and user.marketing_email_opt_in and user.email and user.email_verified),
            bool(account.sms_consent and user.marketing_sms_opt_in and user.phone and user.phone_verified
                 and settings.sms_enabled and "sms" in settings.store.features))


def paid(order):
    return and_(order.paid_at.is_not(None), order.status.not_in(("payment_review", "refunded", "cancelled")))


def newer(order, *, recovery: bool):
    other = aliased(Order)
    stamp = other.created_at if recovery else other.paid_at
    basis = order.created_at if recovery else order.paid_at
    eligible = or_(paid(other), other.status == "pending_payment", other.is_cart & (other.status == "expired")) if recovery else paid(other)
    return exists(select(other.id).where(
        other.user_id == order.user_id, eligible,
        or_(stamp > basis, and_(stamp == basis, other.id > order.id)),
    ))


def newer_cart_payment():
    return exists(select(Order.id).where(Order.user_id == CustomerCart.user_id, paid(Order),
                                        Order.paid_at > CustomerCart.updated_at))


async def delivery_channels(session: AsyncSession, notification: Notification, user: User | None) -> tuple[bool, bool]:
    if not retention.enabled() or not user or not user.is_active or user.is_admin:
        return False, False
    _, rules = await retention.settings(session)
    account = await session.get(RetentionAccount, user.id)
    if not account:
        return False, False
    if notification.kind == RECOVERY and "cart_revision" in notification.payload:
        cart = await session.scalar(select(CustomerCart).where(
            CustomerCart.user_id == user.id, CustomerCart.revision == notification.payload["cart_revision"],
            ~newer_cart_payment(),
        ))
        if not rules.recovery_hours or not cart or not cart.items:
            return False, False
        if datetime.now(UTC) - retention.utc(cart.updated_at) > timedelta(days=14):
            return False, False
        return consent_channels(user, account)
    order_id = notification.payload.get("order_id")
    order = await session.get(Order, order_id) if isinstance(order_id, str) else None
    if not order or order.user_id != user.id:
        return False, False
    if notification.kind == RECOVERY:
        if not rules.recovery_hours or not abandoned(order):
            return False, False
        if datetime.now(UTC) - retention.utc(order.cancelled_at) > timedelta(days=14):
            return False, False
    elif not rules.reengagement_days or (rules.reengagement_tag and rules.reengagement_tag not in user.tags):
        return False, False
    elif not order.paid_at or order.status in {"payment_review", "refunded", "cancelled"}:
        return False, False
    stale = await session.scalar(select(Order.id).where(Order.id == order.id,
                                                       newer(Order, recovery=notification.kind == RECOVERY)))
    return consent_channels(user, account) if not stale else (False, False)


async def expire_rewards(session: AsyncSession, limit: int = 100) -> int:
    if not retention.enabled():
        return 0
    now = datetime.now(UTC)
    due = (await session.execute(select(RetentionAward.user_id, RetentionAward.id).where(
        RetentionAward.remaining > 0, RetentionAward.expires_at <= now,
    ).order_by(RetentionAward.user_id, RetentionAward.id).limit(limit))).all()
    expired = 0
    for user_id, award_id in due:
        await retention.account_for_update(session, user_id)
        award = await session.get(RetentionAward, award_id, populate_existing=True)
        if award and award.remaining:
            retention.expire_award(session, award)
            expired += 1
        # Release each account before advancing, avoiding lock inversions with refunds.
        await session.commit()
    return expired


async def queue_campaigns(session: AsyncSession, limit: int = 40) -> int:
    if not retention.enabled():
        return 0
    _, rules = await retention.settings(session)
    if not (rules.recovery_hours or rules.reengagement_days):
        return 0
    settings = get_settings()
    now = datetime.now(UTC)
    active_email = and_(RetentionAccount.email_consent.is_(True), User.marketing_email_opt_in.is_(True),
                        User.email_verified.is_(True), User.email.is_not(None))
    active_sms = and_(RetentionAccount.sms_consent.is_(True), User.marketing_sms_opt_in.is_(True),
                      User.phone_verified.is_(True), User.phone.is_not(None)) if settings.sms_enabled and "sms" in settings.store.features else False
    base = select(Order, User, RetentionAccount).join(User, Order.user_id == User.id).join(
        RetentionAccount, User.id == RetentionAccount.user_id,
    ).where(User.is_active.is_(True), User.is_admin.is_(False), or_(active_email, active_sms))
    queued = 0
    if rules.recovery_hours:
        cart_key_prefix = "retention:cart:"
        cart_keys = cart_key_prefix + CustomerCart.user_id + ":" + cast(CustomerCart.revision, String)
        carts = select(CustomerCart, User, RetentionAccount).join(User, CustomerCart.user_id == User.id).join(
            RetentionAccount, User.id == RetentionAccount.user_id,
        ).where(
            User.is_active.is_(True), User.is_admin.is_(False), or_(active_email, active_sms),
            func.json_array_length(CustomerCart.items) > 0, ~newer_cart_payment(),
            CustomerCart.updated_at.between(now - timedelta(days=14), now - timedelta(hours=rules.recovery_hours)),
            ~exists(select(Notification.id).where(Notification.dedupe_key == cart_keys)),
        ).order_by(CustomerCart.updated_at, CustomerCart.user_id).limit(limit)
        for cart, user, account in await session.execute(carts):
            if not any(consent_channels(user, account)):
                continue
            await notifications.enqueue_deduped(
                session, RECOVERY, {"cart_revision": cart.revision, "retention": True,
                                    "url": settings.frontend_url.rstrip("/") + "/login?next=%2Fcart"},
                dedupe_key=f"{cart_key_prefix}{cart.user_id}:{cart.revision}", user_id=user.id,
            )
            queued += 1
    for kind, age in ((RECOVERY, rules.recovery_hours), (REENGAGE, rules.reengagement_days)):
        if not age:
            continue
        recovery = kind == RECOVERY
        key_prefix = f"retention:{kind}:"
        query = base.where(~newer(Order, recovery=recovery), ~exists(select(Notification.id).where(
            Notification.dedupe_key == key_prefix + Order.id,
        )))
        if recovery:
            query = query.where(Order.is_cart.is_(True), Order.status == "expired", Order.paid_at.is_(None),
                                Order.cancelled_at.between(now - timedelta(days=14), now - timedelta(hours=age)),
                                ~exists(select(CustomerCart.user_id).where(
                                    CustomerCart.user_id == Order.user_id, func.json_array_length(CustomerCart.items) > 0,
                                )))
        else:
            query = query.where(paid(Order), Order.paid_at.between(now - timedelta(days=age + 30), now - timedelta(days=age)))
            if rules.reengagement_tag:
                names = func.json_each(User.tags) if session.get_bind().dialect.name == "sqlite" else func.json_array_elements_text(User.tags)
                tags = names.table_valued("value")
                query = query.where(exists(select(tags.c.value).where(tags.c.value == rules.reengagement_tag)))
        for order, user, account in await session.execute(query.order_by(Order.created_at, Order.id).limit(limit)):
            email, sms = consent_channels(user, account)
            if not (email or sms):
                continue
            path = f"/login?next={quote(f'/dashboard/rewards?recover={order.id}', safe='')}" if recovery else "/products"
            await notifications.enqueue_deduped(
                session, kind, {"order_id": order.id, "amount_irr": order.amount_irr, "retention": True,
                                "url": settings.frontend_url.rstrip("/") + path},
                dedupe_key=key_prefix + order.id, user_id=user.id,
            )
            queued += 1
    await session.commit()
    return queued
