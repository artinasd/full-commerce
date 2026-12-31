"""Translate merchant columns into the same validated catalog and stock operations."""

import json
from hashlib import sha256

from fastapi import HTTPException
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.models import Order, Plan, Product, Shipment, User
from app.schemas.commerce import BulkVariants, Variant
from app.schemas.schemas import ProductIn
from app.services import catalog, merchandising, referral, sms, stock

COLUMNS = {
    "products": {
        "id": "شناسه محصول",
        "sku": "SKU",
        "slug": "نشانی ثابت",
        "name": "نام محصول",
        "description": "توضیحات",
        "brand": "برند",
        "tagline": "معرفی کوتاه",
        "features": "ویژگی‌ها با |",
        "seo_title": "عنوان سئو",
        "seo_description": "توضیح سئو",
    },
    "variants": {
        "id": "شناسه تنوع",
        "slug": "نشانی ثابت",
        "name": "نام تنوع",
        "sku": "SKU",
        "barcode": "بارکد",
        "price_irr": "قیمت ریال",
        "compare_at_price_irr": "قیمت پیشین ریال",
        "cost_irr": "بهای خرید ریال",
        "fulfillment": "روش تحویل",
        "duration_days": "مدت روز",
        "options": "گزینه‌ها",
        "weight_g": "وزن گرم",
    },
    "customers": {
        "id": "شناسه مشتری",
        "email": "ایمیل",
        "phone": "همراه",
        "first_name": "نام مشتری",
        "tags": "برچسب‌ها با |",
    },
    "inventory": {
        "sku": "SKU",
        "quantity": "تعداد آزاد نهایی",
        "warehouse": "شناسه انبار",
        "reason": "دلیل اصلاح",
    },
}
SAMPLES = {
    "products": {
        "slug": "sample-mug",
        "name": "ماگ سرامیکی",
        "description": "**ماگ** شست‌وشو با دست",
        "brand": "نمونه",
    },
    "variants": {
        "slug": "sample-mug",
        "name": "ماگ سبز",
        "sku": "MUG-GR",
        "barcode": "001234567890",
        "price_irr": "۲۵۰۰۰۰۰",
        "fulfillment": "physical",
        "options": '{"رنگ":"سبز"}',
        "cost_irr": "1500000",
    },
    "customers": {"email": "sample@example.com", "first_name": "مشتری نمونه", "tags": "حضوری|همکار"},
    "inventory": {"sku": "MUG-GR", "quantity": "۵", "warehouse": "main", "reason": "شمارش ابتدای دوره"},
}
EMAIL = TypeAdapter(EmailStr)
NUMBERS = {"price_irr", "compare_at_price_irr", "cost_irr", "duration_days", "weight_g"}


def columns(kind):
    result = COLUMNS[kind].copy()
    if kind == "products" and not get_settings().store.commerce.brands:
        result.pop("brand")
    return result


def cells(kind, data):
    return [[row.get(key) for key in columns(kind)] for row in data]


def registered_customers():
    support = [v.strip() for v in get_settings().support_staff_ids.split(",") if v.strip()]
    guests = select(Order.user_id).join(Shipment).where(Shipment.guest_digest.is_not(None))
    return and_(~User.is_admin,User.id.not_in(support),User.id.not_in(guests))


async def export_rows(session, kind, page):
    if kind == "products":
        query = select(
            Product.id,
            Product.name,
            Product.slug,
            Product.description,
            Product.brand,
            Product.tagline,
            Product.features,
            Product.seo_title,
            Product.seo_description,
        ).order_by(Product.id)
    elif kind == "variants":
        query = (
            select(
                Plan.id,
                Product.slug,
                Plan.name,
                Plan.sku,
                Plan.barcode,
                Plan.price_irr,
                Plan.compare_at_price_irr,
                Plan.cost_irr,
                Plan.fulfillment,
                Plan.duration_days,
                Plan.options,
                Plan.weight_g,
            )
            .join(Product)
            .where(Plan.fulfillment.in_(get_settings().store.commerce.fulfillments))
            .order_by(Plan.product_id, Plan.id)
        )
    elif kind == "customers":
        query = (
            select(User.id, User.first_name, User.email, User.phone, User.tags)
            .where(registered_customers())
            .order_by(User.id)
        )
    else:
        raise HTTPException(404)
    result = []
    for row in (await session.execute(query.offset(500 * (page - 1)).limit(500))).mappings():
        record = dict(row)
        if kind == "variants":
            record["sku"] = record["sku"] or record["id"]
            record["options"] = json.dumps(record["options"] or {}, ensure_ascii=False)
        elif kind == "products":
            record["features"] = "|".join(record["features"])
        else:
            record["tags"] = "|".join(record["tags"])
        result.append(record)
    return cells(kind, result)


def number(value):
    if not value.isdecimal() or len(value) > 16:
        raise ValueError("عدد صحیح و بدون جداکننده لازم است.")
    return int(value)


def claim(seen, identity):
    if identity in seen:
        raise ValueError("ردیف تکراری است.")
    seen.add(identity)


def change(row, fields, label):
    # A confirmed update must still point to the exact record and values reviewed.
    old = {key: getattr(row, key) for key in fields} if row else {}
    signature = sha256(json.dumps(old, sort_keys=True, default=str).encode()).hexdigest()
    return dict(
        action="ویرایش" if row else "ایجاد", target=row.id if row else None, label=label, stamp=signature
    )


async def by_sku(session, sku):
    rows = (
        await session.scalars(
            select(Plan)
            .where(or_(Plan.sku == sku, and_(Plan.sku.is_(None), Plan.id == sku)))
            .with_for_update()
        )
    ).all()
    if len(rows) > 1:
        raise ValueError("شناسه کالا مبهم است.")
    return rows[0] if rows else None


async def product_row(session, data, seen):
    from app.services.storefront_urls import alias_target, namespace_lock

    await namespace_lock(session)
    uid, sku, slug = data.pop("id", None), data.pop("sku", None), data.pop("slug", None)
    if sku:
        plan = await by_sku(session, sku)
        if (
            not plan
            or plan.fulfillment not in get_settings().store.commerce.fulfillments
            or (uid and uid != plan.product_id)
        ):
            raise ValueError("کد کالا با محصول تطابق ندارد. برای کالای جدید ابتدا محصول را بدون SKU بسازید.")
        uid = plan.product_id
    if not uid and not slug:
        raise ValueError("شناسه، نشانی یا SKU لازم است.")
    row = await session.scalar(
        select(Product).where(Product.id == uid if uid else Product.slug == slug).with_for_update()
    )
    if (uid and not row) or (row and slug and row.slug != slug):
        raise ValueError("نشانی ثابت یا شناسه محصول صحیح نیست.")
    slug = row.slug if row else slug
    claim(seen, slug)
    if not data:
        raise ValueError("هیچ ستونی برای تغییر محصول انتخاب نشده است.")
    if "features" in data:
        data["features"] = [s.strip() for s in data["features"].split("|") if s.strip()]
    updates = ProductIn.model_validate({"slug": slug, "name": row.name if row else "", **data})
    result = change(row, data, updates.name)
    if not row:
        if await alias_target(session, "products", slug):
            raise ValueError("این نشانی در تاریخچهٔ فروشگاه محفوظ است.")
        row = Product(slug=slug, is_active=False)
        session.add(row)
    for k in data:
        setattr(row, k, getattr(updates, k))
    if "brand" in data:
        await catalog.link_brand(session, row)
    return result


async def variant_row(session, data, seen):
    uid, sku, slug = data.get("id"), data.get("sku"), data.pop("slug", None)
    if not (uid or sku):
        raise ValueError("شناسه تنوع یا SKU لازم است.")
    plan = await session.get(Plan, uid, with_for_update=True) if uid else await by_sku(session, sku)
    if uid and not plan:
        raise ValueError("شناسه تنوع یافت نشد.")
    product = await session.scalar(
        select(Product)
        .where(Product.id == plan.product_id if plan else Product.slug == slug)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not product or (slug and product.slug != slug):
        raise ValueError("ابتدا محصول مربوط به این نشانی را ثبت کنید.")
    if plan:
        claim(seen, ("id",plan.id))
    if sku:
        claim(seen, ("sku",sku))
    if "options" in data:
        try:
            data["options"] = json.loads(data["options"])
        except (ValueError, RecursionError) as exc:
            raise ValueError('نمونه گزینه‌ها {"رنگ":"سبز"}') from exc
    for key in NUMBERS & data.keys():
        data[key] = number(data[key])
    saved = (
        {k: getattr(plan, k) for k in Variant.model_fields if getattr(plan, k, None) is not None}
        if plan
        else {}
    )
    if not plan and "fulfillment" not in data:
        raise ValueError("روش تحویل را مشخص کنید.")
    variant = Variant.model_validate({**saved, **data, "product_id": product.id})
    result = change(plan, Variant.model_fields, variant.sku or variant.name)
    await merchandising.variants(session, product, BulkVariants(rows=[variant]))
    return result


async def customer_row(session, data, seen):
    uid = data.pop("id", None)
    if "email" in data:
        data["email"] = str(EMAIL.validate_python(data["email"])).lower()
        if len(data["email"]) > 255:
            raise ValueError("ایمیل طولانی است.")
    if "phone" in data:
        data["phone"] = sms.normalize_iran_phone(data["phone"].lstrip("'"))
    match = [getattr(User, key) == data[key] for key in ("email", "phone") if key in data]
    if not (uid or match):
        raise ValueError("ایمیل، شماره همراه یا شناسه لازم است.")
    rows = (
        await session.scalars(select(User).where(registered_customers(),User.id == uid if uid else or_(*match)).with_for_update())
    ).all()
    row = rows[0] if rows else None
    if (
        (uid and not row)
        or len(rows) > 1
        or (
            row
            and (
                row.is_admin
                or any(key in data and data[key] != getattr(row, key) for key in ("email", "phone"))
            )
        )
    ):
        raise ValueError("تطابق مشتری یکتا نیست یا تغییر اطلاعات تماس مجاز نیست.")
    if not row and "email" in data and "phone" in data:
        raise ValueError("برای مشتری جدید فقط یک راه تماس ثبت کنید تا هویت‌ها به اشتباه ادغام نشوند.")
    if len(data.get("first_name", "")) > 120:
        raise ValueError("نام مشتری طولانی است.")
    if "tags" in data:
        tags = list(dict.fromkeys(t.strip() for t in data["tags"].split("|") if t.strip()))
        if len(tags) > 30 or any(len(t) > 36 or any(c in t for c in ",،\r\n") for t in tags):
            raise ValueError("حداکثر ۳۰ برچسب ۳۶ حرفی مجاز است.")
        data["tags"] = tags
    for key in ("email", "phone"):
        if key in data:
            claim(seen, (key, data[key]))
    if row:
        claim(seen, row.id)
    result = change(row, data, data.get("first_name") or "مشتری")
    if row:
        for key in ("tags", "first_name"):
            if key in data:
                setattr(row, key, data[key])
    else:
        session.add(User(**data, referral_code=await referral.unique_referral_code(session)))
    return result


async def inventory_row(session, data, seen):
    plan = await by_sku(session, data.get("sku", ""))
    if not plan or plan.fulfillment != "physical":
        raise ValueError("کد کالا باید مربوط به کالای فیزیکی باشد.")
    depot = data.get("warehouse", "main")
    await stock.require_depot(session, depot)
    claim(seen, (plan.id, depot))
    target = number(data.get("quantity", ""))
    if not 1 <= len(data.get("reason", "")) <= 300 or target > 2_000_000_000:
        raise ValueError("دلیل اصلاح و تعداد معتبر لازم است.")
    before = await stock.stock_count(session, plan.id, depot)
    return dict(
        action=f"اصلاح از {before} به {target}",
        label=data["sku"],
        target=plan.id,
        warehouse=depot,
        quantity=target,
        before=before,
        reason=data["reason"],
    )


async def process(session, kind, payload, actor_id, commit=False):
    """Use a savepoint per row, then atomically keep or discard the whole batch."""
    headers, mapping = payload["headers"], payload["mapping"]
    results, seen, total_delta = [], set(), 0
    operation = {
        "products": product_row,
        "variants": variant_row,
        "customers": customer_row,
        "inventory": inventory_row,
    }[kind]
    batch = await session.begin_nested()
    for n, raw in payload["rows"]:
        data = {k: raw[headers.index(col)] for k, col in mapping.items() if raw[headers.index(col)]}
        try:
            async with session.begin_nested():
                result = await operation(session, data, seen)
                if kind == "inventory":
                    total_delta += abs(result["quantity"] - result["before"])
                    if total_delta > 50000:
                        raise ValueError("حداکثر تغییر در یک فایل ۵۰ هزار واحد است.")
                await session.flush()
        except ValidationError as exc:
            key = exc.errors()[0]["loc"]
            field = columns(kind).get(key[0], str(key[0])) if key else ""
            result = {"error": "مقدار نامعتبر است. " + field}
        except IntegrityError:
            result = {"error": "مقدار تکراری یا ناسازگار است."}
        except (ValueError, HTTPException) as exc:
            result = {"error": str(exc.detail) if isinstance(exc, HTTPException) else str(exc)}
        results.append({"row": n, **result})
    if commit and results == payload["results"] and not any("error" in r for r in results):
        if kind == "inventory":
            for row in sorted(results, key=lambda r: (str(r.get("target") or ""), str(r.get("warehouse") or ""))):
                await stock.adjust_stock(
                    session,
                    row["target"],
                    "correct",
                    row["quantity"],
                    row["reason"],
                    actor_id,
                    row["warehouse"],
                    expected_available=row["before"],
                )
        await batch.commit()
    else:
        await batch.rollback()
        if commit:
            raise HTTPException(409, "داده‌ها تغییر کرده‌اند. پیش‌نمایش را دوباره بررسی کنید.")
    return results
