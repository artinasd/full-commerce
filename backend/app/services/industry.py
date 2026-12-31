"""Typed physical industry extensions on top of shared product and order identities."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.money import MAX_IRR
from app.models import InventoryItem, OrderLine, Plan, Product
from app.models.industry import DeliveryQuote, IndustryProduct
from app.services import vault

PhysicalIndustry = Literal["fashion", "cosmetics", "craft", "books", "electronics", "furniture"]
PHYSICAL_INDUSTRIES = frozenset({"fashion", "cosmetics", "craft", "books", "electronics", "furniture"})
Key = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,31}$")]
Identifier = Annotated[str, Field(min_length=1, max_length=36)]
Value = Annotated[str, Field(min_length=1, max_length=160)]
Selections = Annotated[dict[Key, Value], Field(max_length=12)]


class Details(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SizeRow(Details):
    size: str = Field(min_length=1, max_length=36)
    measurements_cm: dict[Value, Annotated[float, Field(gt=0, le=3000, allow_inf_nan=False)]] = Field(
        min_length=1, max_length=10,
    )


class Choice(Details):
    value: Key
    label: Value
    surcharge_irr: int = Field(default=0, strict=True, ge=0, le=MAX_IRR)


class CustomField(Details):
    key: Key
    label: Value
    instructions: str = Field(default="", max_length=400)
    kind: Literal["choice", "text"]
    required: bool = False
    text_surcharge_irr: int = Field(default=0, strict=True, ge=0, le=MAX_IRR)
    choices: list[Choice] = Field(default_factory=list, max_length=24)

    @model_validator(mode="after")
    def valid_choices(self):
        if self.kind == "choice" and (not self.choices or self.text_surcharge_irr):
            raise ValueError("گزینه‌ها و قیمت هر انتخاب را وارد کنید")
        if self.kind == "text" and self.choices:
            raise ValueError("گزینهٔ متنی فهرست انتخاب ندارد")
        if len({choice.value for choice in self.choices}) != len(self.choices):
            raise ValueError("کلید گزینه تکراری است")
        return self


class Relationship(Details):
    plan_id: Identifier | None = None
    target_plan_id: Identifier
    kind: Literal["coordinates", "routine", "compatible", "series", "complementary"]


class Warranty(Details):
    provider: Value
    days: int = Field(gt=0, le=36500, strict=True)
    terms: str = Field(default="", max_length=1600)


class ProductDetails(Details):
    industry: PhysicalIndustry
    sizes: list[SizeRow] = Field(default_factory=list, max_length=40)
    size_axis: Value = "اندازه"
    color_axis: Value = "رنگ"
    fit_guide: str = Field(default="", max_length=3000)
    ingredients: str = Field(default="", max_length=3000)
    usage: str = Field(default="", max_length=3000)
    warnings: list[Value] = Field(default_factory=list, max_length=20)
    customization: list[CustomField] = Field(default_factory=list, max_length=12)
    lead_days: int | None = Field(default=None, ge=1, le=730, strict=True)
    delivery_quote: bool = False
    warranty: dict[Identifier, Warranty] = Field(default_factory=dict, max_length=250)
    relationships: list[Relationship] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def validate_industry(self):
        keys = [field.key for field in self.customization]
        if len(set(keys)) != len(keys) or len({row.size for row in self.sizes}) != len(self.sizes):
            raise ValueError("اندازه یا کلید سفارشی‌سازی تکراری است")
        if (self.sizes or self.fit_guide) and self.industry != "fashion":
            raise ValueError("راهنمای اندازه فقط برای پوشاک است")
        if (self.ingredients or self.usage or self.warnings) and self.industry != "cosmetics":
            raise ValueError("ترکیبات و هشدار مخصوص محصولات آرایشی است")
        if (self.customization or self.lead_days) and self.industry not in {"craft", "furniture"}:
            raise ValueError("تولید سفارشی برای این کالا فعال نیست")
        if self.warranty and self.industry != "electronics":
            raise ValueError("گارانتی مدل فقط برای الکترونیک است")
        if self.delivery_quote and self.industry != "furniture":
            raise ValueError("استعلام ارسال مخصوص مبلمان است")
        links = [(row.plan_id, row.target_plan_id, row.kind) for row in self.relationships]
        if len(set(links)) != len(links):
            raise ValueError("مدل مرتبط تکراری است")
        return self


def enabled(key: str) -> bool:
    return key in get_settings().store.commerce.industries


async def configurations(session: AsyncSession, product_ids) -> dict[str, ProductDetails]:
    keys = get_settings().store.commerce.industries & PHYSICAL_INDUSTRIES
    if not keys:
        return {}
    rows = await session.scalars(select(IndustryProduct).where(
        IndustryProduct.product_id.in_(product_ids), IndustryProduct.industry.in_(keys),
    ))
    return {row.product_id: ProductDetails.model_validate(row.settings) for row in rows}


async def validate_links(session: AsyncSession, product_id: str, details: ProductDetails) -> None:
    sources = set(details.warranty) | {link.plan_id for link in details.relationships if link.plan_id}
    targets = {link.target_plan_id for link in details.relationships}
    if not sources and not targets:
        return
    pairs = dict((await session.execute(select(Plan.id, Plan.product_id).where(
        Plan.id.in_(sources | targets), Plan.fulfillment == "physical",
    ))).all())
    if any(pairs.get(plan) != product_id for plan in sources) or any(
        target not in pairs or pairs[target] == product_id for target in targets
    ):
        raise HTTPException(422, "مدل‌ها باید متعلق به کالای مبدأ یا کالای مرتبط باشند")


def purchase(details: ProductDetails | None, plan: Plan, selections: Selections) -> tuple[int, dict | None]:
    if not details or plan.fulfillment != "physical":
        if selections:
            raise HTTPException(409, "سفارشی‌سازی برای این مدل در دسترس نیست")
        return 0, None
    if set(selections) - {field.key for field in details.customization}:
        raise HTTPException(409, "گزینه‌های سفارش تغییر کرده‌اند")
    items = []
    for field in details.customization:
        value = selections.get(field.key, "").strip()
        if not value:
            if field.required:
                raise HTTPException(422, f"{field.label} را وارد کنید")
            continue
        if field.kind == "choice":
            choice = next((choice for choice in field.choices if choice.value == value), None)
            if not choice:
                raise HTTPException(409, "گزینهٔ سفارش تغییر کرده است")
            items.append(dict(label=field.label, value=choice.label, surcharge_irr=choice.surcharge_irr))
        else:
            items.append(dict(label=field.label, value=value, surcharge_irr=field.text_surcharge_irr))
    warranty = details.warranty.get(plan.id)
    return sum(row["surcharge_irr"] for row in items), dict(
        industry=details.industry, customization=items, lead_days=details.lead_days,
        warranty=warranty.model_dump() if warranty else None,
    )


def apply_snapshot(line: OrderLine, snapshot: dict | None, unit: InventoryItem | None) -> None:
    if not snapshot and not (unit and any((unit.batch_code, unit.expires_on, unit.serial_number))):
        return
    snapshot = dict(snapshot or {})
    if unit:
        snapshot.update(batch_code=unit.batch_code, expires_on=unit.expires_on.isoformat() if unit.expires_on else None,
                        serial_number=unit.serial_number)
    line.industry_snapshot = vault.encrypt_item(snapshot)
    if snapshot.get("lead_days"):
        line.production_status = "queued"


def line_details(line: OrderLine) -> dict:
    snapshot = vault.decrypt_item(line.industry_snapshot) if line.industry_snapshot else {}
    warranty = snapshot.get("warranty")
    if warranty and line.delivered_at:
        warranty["ends_at"] = (line.delivered_at.replace(tzinfo=UTC) + timedelta(days=warranty["days"])).isoformat()
    return {**snapshot, "production_status": line.production_status}


async def related(session: AsyncSession, details: ProductDetails) -> list[dict]:
    ids = {link.target_plan_id for link in details.relationships}
    if not ids:
        return []
    from app.services.inventory import available_counts

    stock = await available_counts(session, list(ids))
    rows = (await session.execute(select(Plan, Product.slug, Product.name).join(Product).where(
        Plan.id.in_(ids), Product.is_active, Plan.is_active, Plan.fulfillment == "physical",
    ))).all()
    targets = {plan.id: dict(slug=slug, product=name, plan=plan.name, available=stock.get(plan.id, 0) > 0)
               for plan, slug, name in rows}
    return [{**link.model_dump(), **targets[link.target_plan_id]} for link in details.relationships
            if link.target_plan_id in targets]


def today() -> date:
    return datetime.now(ZoneInfo(get_settings().store.timezone)).date()


async def approved_delivery(
    session: AsyncSession, quote_id: str | None, user_id: str | None, list_items, *, required: bool, lock: bool,
) -> DeliveryQuote | None:
    if not required and not quote_id:
        return None
    if not required or not quote_id or not user_id or len(list_items) != 1:
        raise HTTPException(409, "برای این ارسال استعلام معتبر و سبد مجزا لازم است")
    quote = await session.get(DeliveryQuote, quote_id, with_for_update=lock, populate_existing=lock)
    if (not quote or quote.user_id != user_id or quote.plan_id != list_items[0].plan_id
            or quote.quantity != list_items[0].quantity or quote.order_id or quote.fee_irr is None
            or not quote.expires_at or quote.expires_at.replace(tzinfo=UTC) <= datetime.now(UTC)):
        raise HTTPException(409, "استعلام ارسال منقضی یا نامعتبر است")
    return quote


def delivery_fees(quote: DeliveryQuote, delivery: dict, totals: dict, location) -> None:
    delivery["guest"] = False
    if not delivery.get("zone"):
        return
    destination = vault.decrypt_item(quote.encrypted_location)
    if (delivery["zone"] != quote.zone or not location
            or location_model(location.province, location.city, location.postal) != destination["location"]):
        raise HTTPException(409, "نشانی باید با استعلام تأییدشده یکسان باشد")
    groups = delivery.get("groups", {})
    if len(groups) > 1:
        raise HTTPException(409, "استعلام به یک مرسوله محدود است")
    group = next(iter(groups.values()), None)
    if (group["method_id"] if group else "zone-default") != quote.method_id:
        raise HTTPException(422, "روش ارسال را مطابق استعلام انتخاب کنید")
    delta = quote.fee_irr - delivery["irr"]
    if group:
        group.update(fee_irr=quote.fee_irr, is_free=quote.fee_irr == 0)
        group["eligible_methods"] = [
            {**method, "fee_irr": quote.fee_irr, "is_free": quote.fee_irr == 0}
            for method in group["eligible_methods"] if method["id"] == quote.method_id
        ]
    for method in totals:
        if method != "crypto":
            totals[method] += delta
            delivery["fees"][method] = quote.fee_irr
    delivery["irr"] = quote.fee_irr
    delivery["delivery_quote"] = quote.id


def location_model(province: str | None, city: str | None, postal: str | None) -> dict:
    from app.services.normalization import normalize

    return {"province": normalize(province or ""), "city": normalize(city or ""), "postal": normalize(postal or "")}


def production_schedule(lines: list[dict], delivery: dict, *, final: bool) -> None:
    for key, group in delivery.get("groups", {}).items():
        lead = max(((row.get("_industry") or {}).get("lead_days") or 0 for row in lines
                    if row.get("shipment_group") == key), default=0)
        if not lead:
            continue
        earliest = (today() + timedelta(days=lead)).isoformat()
        for method in group["eligible_methods"]:
            for slot in method.get("available_slots", []):
                if slot["date"] < earliest:
                    slot["available"] = False
        if group["kind"] == "scheduled" and (final or group["slot_date"]):
            if (group["slot_date"] or "") < earliest:
                raise HTTPException(409, "بازهٔ ارسال را پس از زمان ساخت انتخاب کنید")


async def require_dispatchable(session: AsyncSession, line: OrderLine) -> None:
    if line.production_status and line.production_status != "ready":
        raise HTTPException(409, "ابتدا تولید سفارش را تکمیل کنید")
    if line.inventory_item_id:
        expires = await session.scalar(select(InventoryItem.expires_on).where(InventoryItem.id == line.inventory_item_id))
        if expires and expires < today():
            raise HTTPException(409, "مهلت مصرف این واحد گذشته است")
