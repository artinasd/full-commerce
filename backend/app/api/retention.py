import secrets
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import get_current_user, permissions_for, require_permissions
from app.core.money import MAX_IRR
from app.models import Order, Plan, Product, User
from app.models.retention import RetentionSettings, RetentionVoucher
from app.services import audit, catalog, retention


def require_retention() -> None:
    if not retention.enabled():
        raise HTTPException(404, "باشگاه مشتریان فعال نیست")


router = APIRouter(tags=["retention"], dependencies=[Depends(require_retention)])
DB = Annotated[AsyncSession, Depends(get_session)]
Marketing = Annotated[User, Depends(require_permissions("marketing"))]
Finance = Annotated[User, Depends(require_permissions("marketing", "finance"))]


def customer(user: Annotated[User, Depends(get_current_user)]) -> User:
    if user.is_admin:
        raise HTTPException(404, "این صفحه مخصوص مشتریان است")
    return user


Customer = Annotated[User, Depends(customer)]


class SettingsIn(retention.Validated):
    revision: int = Field(ge=0, le=2_147_483_646)
    settings: retention.Rules


class ConsentIn(retention.Validated):
    email: bool
    sms: bool


class RedeemIn(retention.Validated):
    points: int = Field(ge=1, le=retention.MAX_AWARD)
    key: str = Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class VoucherIn(retention.Validated):
    label: str = Field(min_length=1, max_length=80)
    recipient: str = Field(min_length=3, max_length=255)
    amount_irr: int = Field(gt=0, le=MAX_IRR)
    valid_days: int = Field(ge=1, le=730)


class ClaimIn(retention.Validated):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")


class ReferralIn(retention.Validated):
    code: str = Field(pattern=r"^[a-zA-Z0-9]{8}$")


def present_voucher(row: RetentionVoucher) -> dict:
    return {"id": row.id, "label": row.label, "amount_irr": row.amount_irr, "recipient_id": row.recipient_id,
            "created_at": retention.utc(row.created_at), "expires_at": retention.utc(row.expires_at),
            "claimed_at": retention.utc(row.claimed_at) if row.claimed_at else None,
            "revoked_at": retention.utc(row.revoked_at) if row.revoked_at else None}


@router.get("/admin/retention")
async def admin_settings(session: DB, actor: Marketing, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    revision, rules = await retention.settings(session)
    finance = "finance" in permissions_for(actor)
    vouchers = (await session.scalars(select(RetentionVoucher).order_by(RetentionVoucher.created_at.desc())
                                          .limit(50))).all() if finance and retention.wallet_enabled() else []
    return {"revision": revision, "settings": rules, "wallet": retention.wallet_enabled(), "finance": finance,
            "vouchers": [present_voucher(row) for row in vouchers]}


@router.put("/admin/retention")
async def save_settings(payload: SettingsIn, session: DB, actor: Marketing):
    revision, prior = await retention.settings(session)
    rules = payload.settings
    if prior.credit_irr_per_point != rules.credit_irr_per_point or prior.gift_vouchers != rules.gift_vouchers:
        if "finance" not in permissions_for(actor):
            raise HTTPException(403, "برای تغییر اعتبار و بن هدیه، دسترسی مالی لازم است")
    if not retention.wallet_enabled() and (rules.credit_irr_per_point or rules.gift_vouchers):
        raise HTTPException(422, "این فروشگاه از پرداخت با کیف پول پشتیبانی نمی‌کند")
    profile = get_settings().store.id
    values = {"revision": payload.revision + 1, "settings": rules.model_dump(mode="json")}
    if revision != payload.revision:
        raise HTTPException(409, "تنظیمات تغییر کرده است. صفحه را دوباره بارگیری کنید")
    if revision:
        query = update(RetentionSettings).where(RetentionSettings.profile == profile,
                                               RetentionSettings.revision == revision).values(**values)
    else:
        query = retention.insert_for(session)(RetentionSettings).values(profile=profile, **values).on_conflict_do_nothing()
    if not await session.scalar(query.returning(RetentionSettings.profile)):
        raise HTTPException(409, "تنظیمات تغییر کرده است. صفحه را دوباره بارگیری کنید")
    audit.log(session, actor.id, "retention_settings", entity="retention", entity_id=profile,
              meta={"revision": revision + 1, "settings": values["settings"]})
    await session.commit()
    return values


@router.post("/admin/retention/vouchers", status_code=201)
async def issue_voucher(payload: VoucherIn, session: DB, actor: Finance, response: Response):
    _, rules = await retention.settings(session)
    if not rules.gift_vouchers or not retention.wallet_enabled():
        raise HTTPException(404, "صدور بن هدیه فعال نیست")
    ident = payload.recipient
    user_id = await session.scalar(select(User.id).where(User.is_active.is_(True), User.is_admin.is_(False), or_(
        User.id == ident, (func.lower(User.email) == ident.lower()) & User.email_verified.is_(True),
        (User.phone == ident) & User.phone_verified.is_(True),
    )))
    if not user_id:
        raise HTTPException(404, "مشتری فعال با این شناسه یا اطلاعات تاییدشده یافت نشد")
    code = secrets.token_urlsafe(24)
    row = RetentionVoucher(
        digest=retention.voucher_digest(code), amount_irr=payload.amount_irr, label=payload.label,
        expires_at=datetime.now(UTC) + timedelta(days=payload.valid_days), recipient_id=user_id, created_by=actor.id,
    )
    session.add(row)
    await session.flush()
    audit.log(session, actor.id, "retention_voucher_issued", entity="retention_voucher", entity_id=row.id,
              meta={"recipient_id": user_id, "amount_irr": row.amount_irr})
    await session.commit()
    response.headers["Cache-Control"] = "private, no-store"
    return {"voucher": present_voucher(row), "code": code}


@router.post("/admin/retention/vouchers/{key}/revoke")
async def revoke_voucher(key: str, session: DB, actor: Finance):
    row = await session.get(RetentionVoucher, key, with_for_update=True)
    if not row:
        raise HTTPException(404, "بن هدیه پیدا نشد")
    if row.claimed_at:
        raise HTTPException(409, "بن هدیه استفاده شده است")
    if not row.revoked_at:
        row.revoked_at = datetime.now(UTC)
        audit.log(session, actor.id, "retention_voucher_revoked", entity="retention_voucher", entity_id=row.id)
        await session.commit()
    return present_voucher(row)


@router.get("/account/retention")
async def account_summary(session: DB, user: Customer, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return await retention.summary(session, user)


@router.put("/account/retention/consent")
async def save_consent(payload: ConsentIn, session: DB, user: Customer):
    user = await session.get(User, user.id, with_for_update=True, populate_existing=True)
    if payload.sms and "sms" not in get_settings().store.features:
        raise HTTPException(422, "دریافت پیامک بازاریابی فعال نیست")
    if (payload.email and not user.email_verified) or (payload.sms and not user.phone_verified):
        raise HTTPException(422, "برای دریافت پیام بازاریابی، ابتدا اطلاعات تماس را تایید کنید")
    account = await retention.account_for_update(session, user.id)
    account.email_consent = user.marketing_email_opt_in = payload.email
    account.sms_consent = user.marketing_sms_opt_in = payload.sms
    account.consent_at = datetime.now(UTC)
    audit.log(session, user.id, "retention_consent", entity="user", entity_id=user.id, meta=payload.model_dump())
    await session.commit()
    return await retention.summary(session, user)


@router.post("/account/retention/redeem")
async def redeem(payload: RedeemIn, session: DB, user: Customer):
    try:
        await retention.redeem_points(session, user, payload.points, payload.key, datetime.now(UTC))
    except retention.RetentionError as exc:
        raise HTTPException(409, str(exc)) from exc
    await session.commit()
    return await retention.summary(session, user)


@router.post("/account/retention/vouchers/claim")
async def claim(payload: ClaimIn, session: DB, user: Customer):
    _, rules = await retention.settings(session)
    if not rules.gift_vouchers or not retention.wallet_enabled():
        raise HTTPException(404, "استفاده از بن هدیه فعال نیست")
    try:
        await retention.claim_voucher(session, user, payload.code, datetime.now(UTC))
    except retention.RetentionError as exc:
        raise HTTPException(409, str(exc)) from exc
    await session.commit()
    return await retention.summary(session, user)


@router.post("/account/retention/referral")
async def join_referral(payload: ReferralIn, session: DB, user: Customer):
    # Serialize edits to the referral graph, so two simultaneous links cannot create a cycle.
    _, rules = await retention.settings(session, lock=True)
    if not rules.referral_points:
        raise HTTPException(404, "برنامه دعوت دوستان فعال نیست")
    referrer = await session.scalar(select(User).where(
        User.referral_code == payload.code.upper(), User.is_active.is_(True), User.is_admin.is_(False),
    ))
    if not referrer or referrer.id == user.id:
        raise HTTPException(422, "کد دعوت معتبر نیست")
    account = await retention.account_for_update(session, user.id)
    if account.referrer_id and account.referrer_id != referrer.id:
        raise HTTPException(409, "کد دعوت قبلاً ثبت شده است")
    if not account.referrer_id:
        has_purchase = await session.scalar(select(Order.id).where(
            Order.user_id == user.id, Order.paid_at.is_not(None), Order.status != "payment_review",
        ).limit(1))
        if has_purchase:
            raise HTTPException(409, "کد دعوت باید پیش از اولین خرید ثبت شود")
        if await retention.would_create_referral_cycle(session, user.id, referrer.id):
            raise HTTPException(422, "کد دعوت معتبر نیست")
        account.referrer_id = referrer.id
        await session.commit()
    return await retention.summary(session, user)


@router.get("/account/retention/recovery/{key}")
async def recover_checkout(key: str, session: DB, user: Customer, response: Response):
    from app.services.retention_jobs import abandoned

    response.headers["Cache-Control"] = "private, no-store"
    _, rules = await retention.settings(session)
    order = await session.get(Order, key)
    if not rules.recovery_hours or not order or order.user_id != user.id or not abandoned(order):
        raise HTTPException(404, "سبد خرید ناتمام پیدا نشد")
    if datetime.now(UTC) - retention.utc(order.cancelled_at) > timedelta(days=14):
        raise HTTPException(404, "سبد خرید ناتمام پیدا نشد")
    quantities = Counter(line.plan_id for line in order.lines)
    products = (await session.scalars(select(Product).join(Plan).where(
        Plan.id.in_(quantities), Product.is_active.is_(True),
    ))).unique().all()
    items = []
    remaining = get_settings().store.commerce.max_cart_units
    for product in await catalog.serialize_products(session, list(products)):
        for plan in product.plans:
            count = min(quantities[plan.id], plan.stock, remaining)
            if count > 0:
                items.append({"plan_id": plan.id, "quantity": count, "name": plan.name, "slug": product.slug,
                              "single": plan.unlimited})
                remaining -= count
    return {"items": items, "unavailable": sum(quantities.values()) - sum(row["quantity"] for row in items)}
