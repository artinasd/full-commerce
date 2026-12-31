"""Merchant shell, current operational alerts and date-bounded reporting."""

import base64
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.people import customers_only, invalidate
from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import permissions_for, require_permissions
from app.core.security import hash_password, verify_password
from app.models import (
    InventoryItem,
    MerchantConfig,
    Notification,
    Order,
    OrderLine,
    Payment,
    Plan,
    Product,
    ReplacementRequest,
    SupportTicket,
    User,
)
from app.models.operations import Reconciliation
from app.services import accounting, audit, photos, postal_verification, shipping, sms
from app.services import merchant_reports as reports
from app.services.preferences import Preferences, enabled_module, preferences

router = APIRouter(tags=["merchant"])
Session = Annotated[AsyncSession, Depends(get_session)]
Staff = Annotated[User, Depends(require_permissions("dashboard"))]
Manager = Annotated[User, Depends(require_permissions("settings"))]
Analyst = Annotated[User, Depends(require_permissions("analytics"))]
LOGO = "/api/store/logo.webp"


@router.get("/store/identity")
async def identity(db: Session):
    return (await preferences(db)).public()


@router.get("/store/logo.webp")
async def logo(db: Session):
    data = await db.scalar(
        select(MerchantConfig.logo_data).where(MerchantConfig.profile == get_settings().store.id)
    )
    if not data:
        raise HTTPException(404)
    return Response(data, media_type="image/webp", headers={"Cache-Control": "no-cache"})


@router.get("/admin/merchant/settings")
async def settings(db: Session, actor: Manager):
    provider = get_settings()
    return dict(
        values=await preferences(db),
        baseline=shipping.rules(),
        smtp=provider.email_enabled,
        sms=sms.provider_summary(),
        gnaf_configured=await postal_verification.is_configured(db),
        cod_supported="cod" in provider.store.providers and "physical" in provider.store.commerce.fulfillments,
        zarinpal=bool(provider.zarinpal_merchant_id.strip()),
        sandbox=provider.zarinpal_sandbox,
        environment=provider.environment,
        minimum=provider.zarinpal_min_irr,
        maximum=provider.zarinpal_max_irr,
    )


class Changes(Preferences):
    upload: str | None = Field(default=None, max_length=2800000)


@router.put("/admin/merchant/settings")
async def save(data: Changes, db: Session, actor: Manager):
    provider = get_settings()
    store = provider.store
    baseline = shipping.rules()
    if data.shipping and (not baseline or baseline.demo != data.shipping.demo):
        raise HTTPException(422, "قواعد ارسال باید در پیکربندی فروشگاه فعال باشند")
    if data.auth.login_mode == "mobile_only" and not provider.sms_enabled:
        raise HTTPException(422, "حالت ورود فقط با موبایل نیازمند پیکربندی فعال پیامک است")
    if data.address_rules.authoritative_postal_check == "required" and not await postal_verification.is_configured(db):
        raise HTTPException(422, "الزامی کردن استعلام رسمی کد پستی نیازمند تنظیم سرویس GNAF است")
    if data.cod.enabled and ("cod" not in store.providers or "physical" not in store.commerce.fulfillments):
        raise HTTPException(422, "پرداخت در محل در پروفایل این فروشگاه مجاز نیست")
    if len(set(data.accounts.model_dump().values())) != len(type(data.accounts).model_fields):
        raise HTTPException(422, "برای هر حساب کد جداگانه وارد کنید")
    if not data.multi_warehouse and await db.scalar(
        select(InventoryItem.id)
        .where(
            InventoryItem.warehouse_id != "main", InventoryItem.status.in_(("available", "reserved", "sold"))
        )
        .limit(1)
    ):
        raise HTTPException(409, "انبارهای دیگر هنوز موجودی یا تعهد فروش دارند")
    values = data.model_dump(mode="json", exclude={"revision", "upload"})
    change = dict(revision=data.revision + 1, settings=values)
    if data.upload:
        try:
            raw = base64.b64decode(data.upload, validate=True)
            _, change["logo_data"] = await run_in_threadpool(photos.optimize, raw)
        except ValueError as exc:
            raise HTTPException(422, "تصویر نشان معتبر نیست") from exc
        values["logo"] = LOGO
    elif data.logo != store.logo and (data.logo != LOGO or (await preferences(db)).logo != LOGO):
        raise HTTPException(422, "تصویر نشان را بارگذاری کنید")
    if data.revision:
        saved = await db.execute(
            update(MerchantConfig)
            .where(MerchantConfig.profile == store.id, MerchantConfig.revision == data.revision)
            .values(**change)
        )
        if not saved.rowcount:
            raise HTTPException(409, "تنظیمات تغییر کرده است. صفحه را تازه کنید")
    else:
        db.add(MerchantConfig(profile=store.id, **change))
    audit.log(db, actor.id, "merchant.update", entity="settings", meta={"revision": change["revision"]})
    try:
        await db.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "تنظیمات تغییر کرده است. صفحه را تازه کنید") from exc
    return {"revision": change["revision"]}


class AccountChange(BaseModel):
    name: str = Field(min_length=1, max_length=120, pattern=r"\S")
    current: str | None = Field(default=None, max_length=128)
    password: str | None = Field(default=None, min_length=12, max_length=128)


@router.patch("/admin/merchant/account")
async def account(data: AccountChange, db: Session, actor: Staff):
    version = actor.session_version
    user = await db.get(User, actor.id, with_for_update=True, populate_existing=True)
    if user.session_version != version or not user.is_active:
        raise HTTPException(401, "دوباره وارد شوید")
    if data.password or data.current:
        if not (
            data.password
            and data.current
            and user.password_hash
            and await run_in_threadpool(verify_password, data.current, user.password_hash)
        ):
            raise HTTPException(422, "رمز فعلی یا جدید معتبر نیست")
        user.password_hash = await run_in_threadpool(hash_password, data.password)
        await invalidate(db, [user])
    user.first_name = data.name.strip()
    audit.log(
        db, user.id, "account.password" if data.password else "account.name", entity="user", entity_id=user.id
    )
    await db.commit()
    return {"ok": True}


@router.get("/admin/merchant")
async def dashboard(db: Session, actor: Staff):
    prefs = await preferences(db)
    caps = permissions_for(actor)
    store = get_settings().store
    alerts = []

    async def add(section, label, stmt, queue=""):
        count = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        if count:
            alerts.append(dict(section=section, label=label, count=count, queue=queue))

    if "finance" in caps and "orders" in caps:
        await add(
            "orders",
            "پرداخت نیازمند بررسی",
            select(Payment.id)
            .outerjoin(Order, Payment.order_id == Order.id)
            .outerjoin(Reconciliation, Reconciliation.payment_id == Payment.id)
            .where(
                Reconciliation.payment_id.is_(None),
                or_(
                    Payment.status == "payment_review",
                    (Order.status == "payment_review") & Payment.verified_at.is_not(None),
                ),
            ),
            "payments",
        )
    if "orders" in caps:
        await add(
            "orders",
            "درخواست مرجوعی",
            select(OrderLine.id).where(OrderLine.status == "return_requested"),
            "return_requested",
        )
        if prefs.delivery_alerts:
            await add(
                "orders",
                "آماده ارسال",
                select(OrderLine.order_id).distinct().where(OrderLine.status == "processing"),
                "processing",
            )
        if "account" in store.commerce.fulfillments:
            await add(
                "replacements",
                "درخواست تعویض حساب",
                select(ReplacementRequest.id).where(ReplacementRequest.status == "pending"),
            )
    if "finance" in caps and "orders" in caps:
        await add(
            "orders",
            "پرداخت در محل تسویه‌نشده",
            select(Payment.id)
            .join(Order, Order.id == Payment.order_id)
            .where(Payment.gateway == "cod", Payment.status == "cod_pending"),
            "cod_pending",
        )
    if prefs.stock_alerts and "inventory" in caps:
        await add("inventory", "تنوع کالا با موجودی کم", reports.low_stock_query(prefs.low_stock), "low")
    if "settings" in caps:
        await add(
            "notifications",
            "پیام ارسال‌نشده",
            select(Notification.id).where(Notification.status == "failed"),
            "failed",
        )
    if "support" in caps and store.classic:
        await add("support", "گفت‌وگوی باز", select(SupportTicket.id).where(SupportTicket.status == "open"))
    recent = []
    if "orders" in caps:
        recent = [
            dict(row)
            for row in (
                await db.execute(
                    select(
                        Order.id,
                        Order.product_label,
                        Order.created_at,
                        Order.status,
                        Order.currency,
                        Order.amount_irr,
                    )
                    .order_by(Order.created_at.desc())
                    .limit(6)
                )
            ).mappings()
        ]
    return dict(
        identity=prefs.public(),
        alerts=alerts,
        recent=recent,
        modules=prefs.model_dump(include={"imports", "analytics", "accounting"}),
    )


@router.get("/admin/merchant/search")
async def search(db: Session, actor: Staff, q: str = Query(min_length=2, max_length=80)):
    caps = permissions_for(actor)
    hits = []

    def match(*columns):
        return or_(*(col.icontains(q, autoescape=True) for col in columns))

    if "catalog" in caps:
        for name, slug in await db.execute(
            select(Product.name, Product.slug)
            .where(
                or_(
                    match(Product.name, Product.slug, Product.id),
                    Product.plans.any(match(Plan.sku, Plan.barcode)),
                )
            )
            .limit(5)
        ):
            hits.append(dict(section="catalog", label=name, query=slug))
    elif "inventory" in caps:
        for name, sku in await db.execute(
            select(Plan.name, Plan.sku).where(match(Plan.sku, Plan.barcode)).limit(5)
        ):
            hits.append(dict(section="inventory", label=name, query=sku or q))
    if "orders" in caps:
        for oid, label in await db.execute(
            select(Order.id, Order.product_label)
            .where(match(Order.id, Order.product_label))
            .order_by(Order.created_at.desc())
            .limit(5)
        ):
            hits.append(dict(section="orders", label=f"{label or ''} · {oid[:8]}", query=oid))
    if "customers" in caps:
        for name, email, phone in await db.execute(
            customers_only()
            .with_only_columns(User.first_name, User.email, User.phone)
            .where(match(User.first_name, User.email, User.phone))
            .limit(5)
        ):
            hits.append(dict(section="customers", label=name or email or phone, query=email or phone or name))
    return hits


@router.get("/admin/merchant/report", dependencies=[Depends(enabled_module("analytics"))])
async def report(db: Session, actor: Analyst, start: date, end: date):
    return await reports.report(db, start, end, await preferences(db))


@router.get("/admin/merchant/report.xlsx", dependencies=[Depends(enabled_module("analytics"))])
async def excel(
    db: Session, start: date, end: date, actor: User = Depends(require_permissions("analytics", "exports"))
):
    result = await reports.report(db, start, end, await preferences(db))
    response = await run_in_threadpool(accounting.workbook, result)
    audit.log(db, actor.id, "reports.export", meta={"start": str(start), "end": str(end)})
    await db.commit()
    return response


@router.get(
    "/admin/merchant/journal",
    dependencies=[Depends(enabled_module("accounting")), Depends(enabled_module("analytics"))],
)
async def journal(
    db: Session,
    start: date,
    end: date,
    adapter: Literal["csv", "xlsx"],
    actor: User = Depends(require_permissions("analytics", "finance", "exports")),
):
    response = await accounting.journal(db, start, end, (await preferences(db)).accounts, adapter)
    audit.log(
        db, actor.id, "accounting.export", meta={"start": str(start), "end": str(end), "adapter": adapter}
    )
    await db.commit()
    return response
