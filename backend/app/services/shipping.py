"""Store-specific delivery rules, advanced Iranian shipping engine, snapshots & guest access."""
from __future__ import annotations

import hmac
import re
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import get_optional_user
from app.core.jalali import PERSIAN_WEEKDAYS, fa_digits, format_jalali, to_latin_digits
from app.core.money import MAX_IRR, MAX_USDT_CENTS
from app.core.security import hash_token
from app.models import Category, Order, ProductCategory, Shipment, User
from app.services import locations, notifications, referral, vault
from app.services.normalization import normalize


class Zone(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    id: str = Field(pattern=r"^[A-Z]{2}(-[A-Z0-9]{1,6})?$")
    label: str = Field(min_length=1, max_length=64)
    irr: int = Field(ge=0, le=MAX_IRR)
    usdt_cents: int = Field(ge=0, le=MAX_USDT_CENTS)
    tax_bps: int = Field(ge=0, le=10000)


class ValueTier(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    min_irr: int = Field(ge=0, le=MAX_IRR)
    max_irr: int | None = Field(default=None, ge=0, le=MAX_IRR)
    fee_irr: int = Field(default=0, ge=0, le=MAX_IRR)
    fee_bps: int = Field(default=0, ge=0, le=10000)


class LocationRateOverride(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    province: str | None = Field(default=None, max_length=80)
    city: str | None = Field(default=None, max_length=80)
    postal_prefix: str | None = Field(default=None, pattern=r"^[0-9]{1,5}$")
    base_irr: int | None = Field(default=None, ge=0, le=MAX_IRR)
    per_weight_step_irr: int | None = Field(default=None, ge=0, le=MAX_IRR)
    free_over_irr: int | None = Field(default=None, ge=0, le=MAX_IRR)
    estimate_min_days: int | None = Field(default=None, ge=0, le=90)
    estimate_max_days: int | None = Field(default=None, ge=0, le=90)


class TimeSlotRule(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    id: str = Field(min_length=1, max_length=32, pattern=r"^[a-zA-Z0-9_-]+$")
    label: str = Field(min_length=1, max_length=64)
    start_hour: int = Field(ge=0, le=23)
    end_hour: int = Field(ge=1, le=24)
    capacity: int = Field(default=20, ge=1, le=10000)
    surcharge_irr: int = Field(default=0, ge=0, le=MAX_IRR)

    @model_validator(mode="after")
    def check_hours(self):
        if self.end_hour <= self.start_hour:
            raise ValueError("ساعت پایان باید بعد از ساعت شروع باشد")
        return self


class ScheduleRule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    lead_hours: int = Field(default=4, ge=0, le=240)
    same_day_cutoff_hour: int | None = Field(default=None, ge=0, le=23)
    horizon_days: int = Field(default=7, ge=1, le=30)
    closed_weekdays: list[int] = Field(default_factory=lambda: [4])  # 4 = Friday in Python weekday()
    slots: list[TimeSlotRule] = Field(min_length=1, max_length=12)


class ShippingMethodRule(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=240)
    active: bool = True
    kind: Literal["standard", "express", "pickup", "scheduled"] = "standard"
    carrier_code: Literal["manual", "tipax", "iran_post", "pickup"] = "manual"
    group: str = Field(default="default", min_length=1, max_length=48, pattern=r"^[a-zA-Z0-9_-]+$")
    pricing_mode: Literal["flat", "weight", "volumetric", "quantity", "order_value", "combined"] = "flat"
    base_irr: int = Field(default=0, ge=0, le=MAX_IRR)
    usdt_cents: int = Field(default=0, ge=0, le=MAX_USDT_CENTS)
    included_weight_g: int = Field(default=1000, ge=0, le=1_000_000)
    weight_step_g: int = Field(default=1000, ge=1, le=1_000_000)
    per_weight_step_irr: int = Field(default=0, ge=0, le=MAX_IRR)
    included_units: int = Field(default=1, ge=0, le=10000)
    per_unit_irr: int = Field(default=0, ge=0, le=MAX_IRR)
    value_tiers: list[ValueTier] = Field(default_factory=list, max_length=20)
    free_over_irr: int | None = Field(default=None, ge=0, le=MAX_IRR)
    min_order_irr: int = Field(default=0, ge=0, le=MAX_IRR)
    max_order_irr: int | None = Field(default=None, ge=0, le=MAX_IRR)
    max_weight_g: int | None = Field(default=None, ge=1, le=10_000_000)
    max_dimension_mm: int | None = Field(default=None, ge=1, le=100_000)
    zones: list[str] = Field(default_factory=list, max_length=500)
    provinces: list[str] = Field(default_factory=list, max_length=31)
    cities: list[str] = Field(default_factory=list, max_length=200)
    excluded_cities: list[str] = Field(default_factory=list, max_length=200)
    postal_prefixes: list[str] = Field(default_factory=list, max_length=100)
    location_overrides: list[LocationRateOverride] = Field(default_factory=list, max_length=100)
    allowed_category_ids: list[str] = Field(default_factory=list, max_length=100)
    excluded_category_ids: list[str] = Field(default_factory=list, max_length=100)
    allowed_product_ids: list[str] = Field(default_factory=list, max_length=200)
    excluded_product_ids: list[str] = Field(default_factory=list, max_length=200)
    cod_allowed: bool = True
    pickup_address: str = Field(default="", max_length=300)
    pickup_hours: str = Field(default="", max_length=160)
    estimate_min_days: int = Field(default=1, ge=0, le=90)
    estimate_max_days: int = Field(default=3, ge=0, le=90)
    schedule: ScheduleRule | None = None

    @model_validator(mode="after")
    def check_method(self):
        if self.estimate_max_days < self.estimate_min_days:
            raise ValueError("حداکثر زمان تخمینی نباید کمتر از حداقل باشد")
        if self.kind == "scheduled" and not self.schedule:
            raise ValueError("روش ارسال زمان‌بندی‌شده نیاز به بازه‌های زمانی دارد")
        return self


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    demo: bool
    guest: bool
    return_days: int = Field(ge=0, le=365)
    zones: list[Zone] = Field(min_length=1, max_length=500)
    default_weight_g: int = Field(default=500, ge=1, le=100_000)
    volumetric_divisor: int = Field(default=6000, ge=1000, le=100_000)
    preparation_days: int = Field(default=0, ge=0, le=30)
    split_by_warehouse: bool = False
    methods: list[ShippingMethodRule] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def unique(self):
        ids = {zone.id for zone in self.zones}
        if len(ids) != len(self.zones) or any("-" in key and key[:2] in ids for key in ids):
            raise ValueError("Overlapping delivery zones")
        method_ids = [m.id for m in self.methods]
        if len(set(method_ids)) != len(method_ids):
            raise ValueError("شناسه روش‌های ارسال باید یکتا باشد")
        return self


class LocationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    province: str | None = Field(default=None, max_length=80)
    city: str | None = Field(default=None, max_length=80)
    postal: str | None = Field(default=None, max_length=24)


class GroupSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    method_id: str = Field(min_length=1, max_length=48)
    slot_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    slot_id: str | None = Field(default=None, max_length=32)


@lru_cache
def load_rules(path: Path, production: bool) -> Rules | None:
    if not path.is_file():
        return None
    rules = Rules.model_validate_json(path.read_text(encoding="utf-8"))
    return None if production and rules.demo else rules


def rules() -> Rules | None:
    settings = get_settings()
    if "physical" not in settings.store.commerce.fulfillments:
        return None
    return load_rules(settings.store.directory / "shipping.json", settings.is_production)


class Address(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(default="", max_length=60)
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr | Literal[""] | None = None
    phone: str = Field(min_length=6, max_length=28)
    national_id: str = Field(default="", max_length=20)
    country: str = Field(default="", max_length=4)
    street: str = Field(min_length=3, max_length=180)
    building_number: str = Field(default="", max_length=24)
    unit: str = Field(default="", max_length=24)
    floor: str = Field(default="", max_length=16)
    city: str = Field(min_length=2, max_length=80)
    postal: str = Field(default="", max_length=24)
    region: str = Field(default="", max_length=80)
    delivery_instructions: str = Field(default="", max_length=400)
    is_recipient_self: bool = True

    @field_validator("phone")
    @classmethod
    def check_phone(cls, value: str) -> str:
        cleaned = re.sub(r"[\s]+", " ", to_latin_digits(value).strip())
        if not re.fullmatch(r"\+?[0-9][0-9 ()-]{5,23}", cleaned):
            raise ValueError("شماره تماس معتبر نیست")
        return cleaned

    @field_validator("postal")
    @classmethod
    def normalize_postal(cls, value: str) -> str:
        return re.sub(r"[\s\-]+", "", to_latin_digits(value or "").strip())


def validate_address_for_zone(
    address: Address,
    zone_id: str | None,
    *,
    require_postal: bool = True,
    allow_po_box: bool = False,
    require_building_number: bool = False,
    require_national_id: bool = False,
    postal_verification_status: str = "unverified",
) -> dict[str, Any]:
    """Validate and normalize address details. Enforces Iranian rules when destination is IR*."""
    from app.services.sms import normalize_iran_phone

    details = address.model_dump(mode="json")
    country = (zone_id[:2] if zone_id else address.country or ("IR" if not get_settings().store.english else "")).upper()
    details["country"] = country or "IR"
    is_iran = details["country"] == "IR"

    if is_iran:
        details["phone"] = normalize_iran_phone(details["phone"])
        if require_postal or details["postal"]:
            details["postal"] = locations.validate_iran_postal_code(
                details["postal"], allow_po_box=allow_po_box
            )
            if postal_verification_status == "unverified":
                postal_verification_status = "format_only"
        if require_building_number and not details.get("building_number"):
            raise ValueError("وارد کردن پلاک الزامی است")
        if require_national_id:
            if not details.get("national_id"):
                raise ValueError("وارد کردن کد ملی الزامی است")
            details["national_id"] = locations.validate_iran_national_id(details["national_id"])
        elif details.get("national_id"):
            details["national_id"] = locations.validate_iran_national_id(details["national_id"])

        region_raw = details.get("region") or ""
        if zone_id and "-" in zone_id and not region_raw:
            prov = locations.get_province(zone_id)
            region_raw = prov["name_fa"] if prov else zone_id.split("-", 1)[1]
        if region_raw:
            prov, city = locations.validate_iran_province_city(region_raw, details["city"])
            details["region"] = prov["name_fa"]
            details["province_code"] = prov["code"]
            details["city"] = city["name_fa"]
    else:
        if not details.get("postal") or len(details["postal"]) < 2:
            raise ValueError("Postal code is required")
        if zone_id and "-" in zone_id:
            details["region"] = zone_id.split("-", 1)[1]

    # Clean empty email to None so serializers remain clean
    if details.get("email") == "":
        details["email"] = None
    details["postal_verification_status"] = postal_verification_status
    return details


def volumetric_weight_g(dimensions_mm: list[int] | None, divisor: int = 6000) -> int:
    if not dimensions_mm or len(dimensions_mm) != 3:
        return 0
    length, width, height = dimensions_mm
    if length <= 0 or width <= 0 or height <= 0:
        return 0
    # dimensions are in mm; cm^3 = mm^3 / 1000; kg = cm^3 / divisor; g = kg * 1000 = mm^3 / divisor
    # Ceiling division so weight is never undercharged.
    return (int(length) * int(width) * int(height) + divisor - 1) // divisor


def round_tax(amount: int, bps: int) -> int:
    return (amount * bps + 5000) // 10000


def line_tax(line: dict, method: str, bps: int, *, fallback: str | None = None) -> int:
    if method != "crypto" and "net_irr" in line:
        return sum(round_tax(amount, bps) for amount in line["net_irr"])
    amount = line[fallback] if fallback else line["amounts"][method]
    return round_tax(amount, bps) * line["quantity"]


def _norm_set(values: list[str]) -> set[str]:
    return {normalize(v) for v in values if v}


def _match_location_override(
    method: ShippingMethodRule,
    province: str | None,
    city: str | None,
    postal: str | None,
) -> LocationRateOverride | None:
    norm_prov = normalize(province or "")
    prov_obj = locations.get_province(province) if province else None
    prov_code = normalize(prov_obj["code"]) if prov_obj else ""
    prov_name = normalize(prov_obj["name_fa"]) if prov_obj else norm_prov
    norm_city = normalize(city or "")
    clean_postal = re.sub(r"\D", "", to_latin_digits(postal or ""))

    best: tuple[int, LocationRateOverride] | None = None
    for ov in method.location_overrides:
        score = 0
        if ov.postal_prefix:
            if not clean_postal.startswith(ov.postal_prefix):
                continue
            score += 100 + len(ov.postal_prefix)
        if ov.city:
            if normalize(ov.city) != norm_city:
                continue
            score += 50
        if ov.province:
            ov_p = locations.get_province(ov.province)
            ov_norm = normalize(ov_p["name_fa"]) if ov_p else normalize(ov.province)
            ov_code = normalize(ov_p["code"]) if ov_p else ""
            if ov_norm not in {prov_name, norm_prov} and (not ov_code or ov_code != prov_code):
                continue
            score += 20
        if best is None or score > best[0]:
            best = (score, ov)
    return best[1] if best else None


def _compute_method_fee(
    method: ShippingMethodRule,
    group_lines: list[dict],
    policy: Rules,
    province: str | None,
    city: str | None,
    postal: str | None,
    selected_slot: TimeSlotRule | None = None,
) -> tuple[int, int, int, int, bool, int, int]:
    """Returns (fee_irr, fee_usdt_cents, actual_weight_g, billed_weight_g, is_free, min_days, max_days)."""
    override = _match_location_override(method, province, city, postal)
    base_irr = override.base_irr if override and override.base_irr is not None else method.base_irr
    per_step = (
        override.per_weight_step_irr
        if override and override.per_weight_step_irr is not None
        else method.per_weight_step_irr
    )
    free_over = (
        override.free_over_irr
        if override and override.free_over_irr is not None
        else method.free_over_irr
    )
    min_days = (
        override.estimate_min_days
        if override and override.estimate_min_days is not None
        else method.estimate_min_days
    )
    max_days = (
        override.estimate_max_days
        if override and override.estimate_max_days is not None
        else method.estimate_max_days
    )
    min_days += policy.preparation_days
    max_days += policy.preparation_days

    subtotal_irr = sum(row["amount_irr"] * row["quantity"] for row in group_lines)
    total_units = sum(row["quantity"] for row in group_lines)
    actual_weight = 0
    vol_weight = 0
    for row in group_lines:
        unit_w = int(row.get("weight_g") or policy.default_weight_g)
        unit_v = volumetric_weight_g(row.get("dimensions_mm"), policy.volumetric_divisor)
        actual_weight += unit_w * row["quantity"]
        vol_weight += max(unit_w, unit_v) * row["quantity"]
    billed_weight = vol_weight if method.pricing_mode in {"volumetric", "combined"} else actual_weight

    if method.kind == "pickup":
        return 0, 0, actual_weight, actual_weight, True, min_days, max_days

    if free_over is not None and subtotal_irr >= free_over:
        surcharge = selected_slot.surcharge_irr if selected_slot else 0
        return surcharge, 0, actual_weight, billed_weight, (surcharge == 0), min_days, max_days

    fee = base_irr
    mode = method.pricing_mode
    if mode in {"weight", "volumetric", "combined"}:
        extra_w = max(0, billed_weight - method.included_weight_g)
        if extra_w > 0:
            steps = (extra_w + method.weight_step_g - 1) // method.weight_step_g
            fee += steps * per_step
    if mode in {"quantity", "combined"}:
        extra_u = max(0, total_units - method.included_units)
        fee += extra_u * method.per_unit_irr
    if mode in {"order_value", "combined"} and method.value_tiers:
        for tier in method.value_tiers:
            if subtotal_irr >= tier.min_irr and (tier.max_irr is None or subtotal_irr <= tier.max_irr):
                tier_fee = tier.fee_irr + round_tax(subtotal_irr, tier.fee_bps)
                fee = tier_fee if mode == "order_value" else fee + tier_fee
                break
    if selected_slot:
        fee += selected_slot.surcharge_irr
    return fee, method.usdt_cents, actual_weight, billed_weight, (fee == 0), min_days, max_days


async def _category_descendants(session: AsyncSession, seed_ids: set[str]) -> set[str]:
    if not seed_ids:
        return set()
    rows = list((await session.execute(select(Category.id, Category.parent_id))).all())
    children: dict[str | None, list[str]] = {}
    for cid, parent_id in rows:
        children.setdefault(parent_id, []).append(cid)
    visited = set(seed_ids)
    stack = list(seed_ids)
    while stack:
        current = stack.pop()
        for child in children.get(current, []):
            if child not in visited:
                visited.add(child)
                stack.append(child)
    return visited


async def _slot_counts(session: AsyncSession, method_id: str, dates: list[str]) -> dict[tuple[str, str], int]:
    if not dates:
        return {}
    date_set = set(dates)
    counts: dict[tuple[str, str], int] = {}
    # Bound the scan to orders created within the active scheduling horizon rather than full history.
    horizon_cutoff = datetime.now(UTC) - timedelta(days=65)
    stmt = (
        select(Shipment.shipping_snapshot)
        .join(Order, Order.id == Shipment.order_id)
        .where(
            Order.status.notin_(("cancelled", "expired")),
            Order.created_at >= horizon_cutoff,
            Shipment.shipping_snapshot.is_not(None),
        )
    )
    for snap in await session.scalars(stmt):
        if not isinstance(snap, dict):
            continue
        for grp in (snap.get("groups") or {}).values():
            if not isinstance(grp, dict) or grp.get("method_id") != method_id:
                continue
            s_date = grp.get("slot_date")
            s_id = grp.get("slot_id")
            if s_date in date_set and s_id:
                key = (s_date, s_id)
                counts[key] = counts.get(key, 0) + 1
    return counts


async def _available_slots(session: AsyncSession, method: ShippingMethodRule) -> list[dict[str, Any]]:
    if not method.schedule:
        return []
    settings = get_settings()
    tz = ZoneInfo(settings.store.timezone)
    now_local = datetime.now(tz)
    earliest = now_local + timedelta(hours=method.schedule.lead_hours)
    dates: list[tuple[str, datetime]] = []
    for offset in range(method.schedule.horizon_days + 1):
        if offset == 0 and method.schedule.same_day_cutoff_hour is not None:
            if now_local.hour >= method.schedule.same_day_cutoff_hour:
                continue
        day = (now_local + timedelta(days=offset)).date()
        if day.weekday() in method.schedule.closed_weekdays:
            continue
        dates.append((day.isoformat(), datetime(day.year, day.month, day.day, tzinfo=tz)))
    iso_dates = [d[0] for d in dates]
    used = await _slot_counts(session, method.id, iso_dates)
    out: list[dict[str, Any]] = []
    for iso_date, day_dt in dates:
        if len(out) >= method.schedule.horizon_days * len(method.schedule.slots):
            break
        weekday_fa = PERSIAN_WEEKDAYS[day_dt.weekday()]
        jalali_label = format_jalali(day_dt, settings.store.timezone, include_time=False, month_name=True)
        for slot in method.schedule.slots:
            slot_start = day_dt.replace(hour=slot.start_hour, minute=0)
            if slot_start < earliest:
                continue
            taken = used.get((iso_date, slot.id), 0)
            remaining = max(0, slot.capacity - taken)
            out.append(
                {
                    "date": iso_date,
                    "slot_id": slot.id,
                    "label": f"{weekday_fa} {jalali_label} — {slot.label}",
                    "short_label": slot.label,
                    "jalali_date": jalali_label,
                    "surcharge_irr": slot.surcharge_irr,
                    "remaining": remaining,
                    "available": remaining > 0,
                }
            )
    return out


async def lock_selected_slots(
    session: AsyncSession, selections: dict[str, GroupSelection] | None,
) -> None:
    """Serialize checks and reservation writes for the same delivery slot."""
    if not selections or session.get_bind().dialect.name != "postgresql":
        return
    keys = {
        f"shipping-slot:{selection.method_id}:{selection.slot_date}:{selection.slot_id}"
        for selection in selections.values() if selection.slot_date and selection.slot_id
    }
    for key in sorted(keys):
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key})


async def active_rules(session: AsyncSession) -> Rules | None:
    from app.services.preferences import preferences

    baseline = rules()
    if not baseline:
        return None
    override = (await preferences(session)).shipping
    if not override or (override.demo and get_settings().is_production):
        return baseline
    return override


def _estimate_label(min_days: int, max_days: int, english: bool) -> str:
    if min_days == 0 and max_days == 0:
        return "Same day" if english else "تحویل همان روز"
    if min_days == max_days:
        return f"{min_days} days" if english else f"{fa_digits(min_days)} روز کاری"
    return (
        f"{min_days}–{max_days} business days"
        if english
        else f"{fa_digits(min_days)} تا {fa_digits(max_days)} روز کاری"
    )


async def evaluate_shipping(
    session: AsyncSession,
    lines: list[dict],
    destination: str | None,
    totals: dict,
    *,
    policy: Rules | None = None,
    location: LocationInput | None = None,
    shipping_selection: dict[str, GroupSelection] | None = None,
    shipping_method: str | None = None,
) -> dict | None:
    physical = [row for row in lines if row["fulfillment"] == "physical"]
    if not physical:
        if destination:
            raise HTTPException(422, "Unexpected destination")
        return None
    policy = policy or rules()
    if not policy:
        raise HTTPException(409, "Shipping is disabled")
    options = [{"id": z.id, "label": z.label} for z in policy.zones]
    info: dict[str, Any] = {
        "options": options,
        "guest": policy.guest and len(lines) == len(physical),
        "return_days": policy.return_days,
        "zone": destination,
        "fees": {},
        "taxes": {},
        "groups": {},
        "method_id": None,
        "method_name": None,
        "estimate_label": None,
    }
    if not destination:
        totals.clear()
        return info
    zone = next((z for z in policy.zones if z.id == destination), None)
    if not zone:
        raise HTTPException(422, "Unsupported destination")

    # Simple flat zone fallback when no advanced methods are defined
    if not policy.methods:
        info.update(tax_bps=zone.tax_bps, label=zone.label, irr=zone.irr)
        for row in physical:
            row["shipment_group"] = "default"
        for method in totals:
            tax = sum(line_tax(row, method, zone.tax_bps) for row in physical)
            freight = zone.usdt_cents if method == "crypto" else zone.irr
            info["taxes"][method], info["fees"][method] = tax, freight
            totals[method] += tax + freight
        return info

    # Fetch category assignments for product/category eligibility filtering
    product_ids = {row["product_id"] for row in physical if row.get("product_id")}
    prod_cats: dict[str, set[str]] = {}
    if product_ids:
        for pid, cid in (
            await session.execute(
                select(ProductCategory.product_id, ProductCategory.category_id).where(
                    ProductCategory.product_id.in_(product_ids)
                )
            )
        ).all():
            prod_cats.setdefault(pid, set()).add(cid)

    # Pre-expand category trees for all methods
    expanded_allowed: dict[str, set[str]] = {}
    expanded_excluded: dict[str, set[str]] = {}
    for m in policy.methods:
        if m.allowed_category_ids:
            expanded_allowed[m.id] = await _category_descendants(session, set(m.allowed_category_ids))
        if m.excluded_category_ids:
            expanded_excluded[m.id] = await _category_descendants(session, set(m.excluded_category_ids))

    # Partition physical lines into shipment groups
    groups_map: dict[str, list[dict]] = {}
    for row in physical:
        if policy.split_by_warehouse and row.get("warehouse_id"):
            grp_key = str(row["warehouse_id"])
        else:
            grp_key = "default"
            # If a product/category is restricted exclusively to a named non-default group, isolate it
            pid = row.get("product_id")
            pcats = prod_cats.get(pid, set()) if pid else set()
            for m in policy.methods:
                if not m.active or m.group == "default":
                    continue
                in_allowed_cat = bool(expanded_allowed.get(m.id) and pcats & expanded_allowed[m.id])
                in_allowed_prod = bool(pid and pid in m.allowed_product_ids)
                if in_allowed_cat or in_allowed_prod:
                    grp_key = m.group
                    break
        row["shipment_group"] = grp_key
        groups_map.setdefault(grp_key, []).append(row)

    province = location.province if location else None
    city = location.city if location else None
    postal = to_latin_digits(location.postal or "").strip() if location and location.postal else None
    prov_obj = locations.get_province(province) if province else None
    prov_norm = normalize(prov_obj["name_fa"]) if prov_obj else normalize(province or "")
    prov_code = normalize(prov_obj["code"]) if prov_obj else ""
    city_norm = normalize(city or "")
    clean_postal = re.sub(r"\D", "", postal or "")
    english = get_settings().store.english

    total_irr_freight = 0
    total_usdt_freight = 0
    selected_map = shipping_selection or {}
    groups_out: dict[str, Any] = {}

    for grp_key, grp_lines in groups_map.items():
        subtotal_irr = sum(row["amount_irr"] * row["quantity"] for row in grp_lines)
        total_w = sum(int(row.get("weight_g") or policy.default_weight_g) * row["quantity"] for row in grp_lines)
        max_dim = max(
            (max(row["dimensions_mm"]) for row in grp_lines if row.get("dimensions_mm")),
            default=0,
        )
        eligible: list[dict[str, Any]] = []
        for m in policy.methods:
            if not m.active:
                continue
            if m.group != grp_key and not (grp_key == "default" and m.group == "default"):
                continue
            if m.zones and destination not in m.zones:
                continue
            if m.provinces and province:
                allowed_p = set()
                for p in m.provinces:
                    po = locations.get_province(p)
                    allowed_p.add(normalize(po["name_fa"]) if po else normalize(p))
                    if po:
                        allowed_p.add(normalize(po["code"]))
                if prov_norm not in allowed_p and (not prov_code or prov_code not in allowed_p):
                    continue
            elif m.provinces and not province:
                continue
            if m.cities and city:
                if city_norm not in _norm_set(m.cities):
                    continue
            elif m.cities and not city:
                continue
            if m.excluded_cities and city and city_norm in _norm_set(m.excluded_cities):
                continue
            if m.postal_prefixes and clean_postal:
                if not any(clean_postal.startswith(pref) for pref in m.postal_prefixes):
                    continue
            elif m.postal_prefixes and not clean_postal:
                continue
            if subtotal_irr < m.min_order_irr:
                continue
            if m.max_order_irr is not None and subtotal_irr > m.max_order_irr:
                continue
            if m.max_weight_g is not None and total_w > m.max_weight_g:
                continue
            if m.max_dimension_mm is not None and max_dim > m.max_dimension_mm:
                continue
            # Check product & category rules across all items in the group
            ok_items = True
            for row in grp_lines:
                pid = row.get("product_id")
                pcats = prod_cats.get(pid, set()) if pid else set()
                if m.excluded_product_ids and pid in m.excluded_product_ids:
                    ok_items = False
                    break
                if m.excluded_category_ids and pcats & expanded_excluded.get(m.id, set()):
                    ok_items = False
                    break
                if m.allowed_product_ids and pid not in m.allowed_product_ids:
                    ok_items = False
                    break
                if m.allowed_category_ids and not (pcats & expanded_allowed.get(m.id, set())):
                    ok_items = False
                    break
            if not ok_items:
                continue

            slots = await _available_slots(session, m) if m.kind == "scheduled" else []
            fee_irr, fee_usdt, act_w, bill_w, is_free, min_d, max_d = _compute_method_fee(
                m, grp_lines, policy, province, city, clean_postal
            )
            eligible.append(
                {
                    "id": m.id,
                    "name": m.name,
                    "description": m.description,
                    "kind": m.kind,
                    "carrier_code": m.carrier_code,
                    "fee_irr": fee_irr,
                    "fee_usdt_cents": fee_usdt,
                    "is_free": is_free,
                    "actual_weight_g": act_w,
                    "billed_weight_g": bill_w,
                    "estimate_min_days": min_d,
                    "estimate_max_days": max_d,
                    "estimate_label": _estimate_label(min_d, max_d, english),
                    "cod_allowed": m.cod_allowed,
                    "pickup_address": m.pickup_address,
                    "pickup_hours": m.pickup_hours,
                    "available_slots": slots,
                    "_rule": m,
                }
            )

        if not eligible:
            # Fallback to flat zone rate only if no location filter was passed yet
            if not province and not city and grp_key == "default":
                fee_irr = zone.irr
                groups_out[grp_key] = {
                    "method_id": "zone-default",
                    "method_name": zone.label,
                    "carrier_code": "manual",
                    "kind": "standard",
                    "fee_irr": fee_irr,
                    "fee_usdt_cents": zone.usdt_cents,
                    "is_free": fee_irr == 0,
                    "estimate_label": _estimate_label(1, 3, english),
                    "cod_allowed": True,
                    "slot_date": None,
                    "slot_id": None,
                    "slot_label": None,
                    "line_plan_ids": [r["plan_id"] for r in grp_lines],
                    "eligible_methods": [],
                }
                total_irr_freight += fee_irr
                total_usdt_freight += zone.usdt_cents
                continue
            raise HTTPException(409, "روش ارسالی برای نشانی یا کالاهای انتخاب‌شده فعال نیست")

        sel = selected_map.get(grp_key)
        desired_id = sel.method_id if sel else (shipping_method if grp_key == "default" else None)
        chosen = next((e for e in eligible if e["id"] == desired_id), None)
        if desired_id and not chosen:
            raise HTTPException(422, "روش ارسال انتخاب‌شده برای این سبد مجاز نیست")
        if not chosen:
            chosen = eligible[0]

        rule: ShippingMethodRule = chosen["_rule"]
        chosen_slot: TimeSlotRule | None = None
        slot_date = sel.slot_date if sel else None
        slot_id = sel.slot_id if sel else None
        slot_label: str | None = None
        if rule.kind == "scheduled" and (slot_date or slot_id):
            match_slot = next(
                (s for s in chosen["available_slots"] if s["date"] == slot_date and s["slot_id"] == slot_id),
                None,
            )
            if not match_slot or not match_slot["available"]:
                raise HTTPException(409, "بازهٔ زمانی انتخاب‌شده تکمیل یا نامعتبر است")
            slot_label = match_slot["label"]
            chosen_slot = next((s for s in rule.schedule.slots if s.id == slot_id), None) if rule.schedule else None

        fee_irr, fee_usdt, act_w, bill_w, is_free, min_d, max_d = _compute_method_fee(
            rule, grp_lines, policy, province, city, clean_postal, chosen_slot
        )
        # Strip internal rule reference before serialization / digesting
        clean_eligible = [{k: v for k, v in e.items() if k != "_rule"} for e in eligible]
        groups_out[grp_key] = {
            "method_id": rule.id,
            "method_name": rule.name,
            "carrier_code": rule.carrier_code,
            "kind": rule.kind,
            "fee_irr": fee_irr,
            "fee_usdt_cents": fee_usdt,
            "is_free": is_free,
            "actual_weight_g": act_w,
            "billed_weight_g": bill_w,
            "estimate_min_days": min_d,
            "estimate_max_days": max_d,
            "estimate_label": _estimate_label(min_d, max_d, english),
            "cod_allowed": rule.cod_allowed,
            "pickup_address": rule.pickup_address,
            "pickup_hours": rule.pickup_hours,
            "slot_date": slot_date,
            "slot_id": slot_id,
            "slot_label": slot_label,
            "line_plan_ids": [r["plan_id"] for r in grp_lines],
            "eligible_methods": clean_eligible,
        }
        total_irr_freight += fee_irr
        total_usdt_freight += fee_usdt

    primary = groups_out.get("default") or next(iter(groups_out.values()))
    info.update(
        tax_bps=zone.tax_bps,
        label=zone.label,
        irr=total_irr_freight,
        groups=groups_out,
        method_id=primary["method_id"],
        method_name=primary["method_name"],
        estimate_label=primary["estimate_label"],
    )
    for method in totals:
        tax = sum(line_tax(row, method, zone.tax_bps) for row in physical)
        freight = total_usdt_freight if method == "crypto" else total_irr_freight
        info["taxes"][method], info["fees"][method] = tax, freight
        totals[method] += tax + freight
    return info


def charges(lines: list[dict], destination: str | None, totals: dict, *, policy: Rules | None = None) -> dict | None:
    """Synchronous legacy zone-only charge helper preserved for unit tests."""
    physical = [row for row in lines if row["fulfillment"] == "physical"]
    if not physical:
        if destination:
            raise HTTPException(422, "Unexpected destination")
        return None
    policy = policy or rules()
    if not policy:
        raise HTTPException(409, "Shipping is disabled")
    options = [{"id": z.id, "label": z.label} for z in policy.zones]
    info = {
        "options": options,
        "guest": policy.guest and len(lines) == len(physical),
        "return_days": policy.return_days,
        "zone": destination,
        "fees": {},
        "taxes": {},
    }
    if not destination:
        totals.clear()
        return info
    zone = next((z for z in policy.zones if z.id == destination), None)
    if not zone:
        raise HTTPException(422, "Unsupported destination")
    info.update(tax_bps=zone.tax_bps, label=zone.label, irr=zone.irr)
    for method in totals:
        tax = sum(round_tax(row["amounts"][method], zone.tax_bps) * row["quantity"] for row in physical)
        freight = zone.usdt_cents if method == "crypto" else zone.irr
        info["taxes"][method], info["fees"][method] = tax, freight
        totals[method] += tax + freight
    return info


def allocate(order: Order, info: dict) -> None:
    physical = [line for line in order.lines if line.fulfillment == "physical"]
    if not physical:
        order.amount_irr = sum(line.amount_irr for line in order.lines)
        return
    groups = info.get("groups") or {}
    if groups and order.currency == "IRR":
        for grp_key, grp in groups.items():
            grp_lines = [line for line in physical if (line.shipment_group or "default") == grp_key]
            if not grp_lines:
                continue
            fee = int(grp["fee_irr"])
            count = len(grp_lines)
            for i, line in enumerate(grp_lines):
                share = fee // count + int(i < fee % count)
                line.freight = share
                line.tax = round_tax(line.amount, info["tax_bps"])
                line.amount += line.tax + line.freight
                line.amount_irr += round_tax(line.amount_irr, info["tax_bps"]) + share
    else:
        fee = info["fees"][order.payment_method]
        count = len(physical)
        for i, line in enumerate(physical):
            line.freight = fee // count + int(i < fee % count)
            line.tax = round_tax(line.amount, info["tax_bps"])
            line.amount += line.tax + line.freight
            line.amount_irr += (
                round_tax(line.amount_irr, info["tax_bps"])
                + info["irr"] // count
                + int(i < info["irr"] % count)
            )
    # Allocate COD fee across physical lines if present
    cod_fee = int(info.get("cod_fee") or 0) if order.payment_method == "cod" else 0
    if cod_fee > 0:
        count = len(physical)
        for i, line in enumerate(physical):
            share = cod_fee // count + int(i < cod_fee % count)
            line.cod_fee = share
            line.amount += share
            line.amount_irr += share
    order.amount_irr = sum(line.amount_irr for line in order.lines)


def snapshot(
    address: Address,
    info: dict,
    token: str | None,
    *,
    normalized_details: dict[str, Any] | None = None,
    cod_fee_irr: int = 0,
) -> Shipment:
    if normalized_details is not None:
        details = dict(normalized_details)
    else:
        details = address.model_dump(mode="json")
        details["country"] = info["zone"][:2]
        if "-" in info["zone"]:
            details["region"] = info["zone"].split("-")[1]
        elif not address.region:
            raise HTTPException(422, "Region required")
    verification_status = str(details.pop("postal_verification_status", "unverified"))
    clean_groups = {
        key: {k: v for k, v in grp.items() if k != "eligible_methods"}
        for key, grp in (info.get("groups") or {}).items()
    }
    snap = {
        "zone": info["zone"],
        "zone_label": info.get("label"),
        "groups": clean_groups,
        "estimate_label": info.get("estimate_label"),
        "fees": info.get("fees"),
        "taxes": info.get("taxes"),
        "cod_fee_irr": cod_fee_irr,
    }
    return Shipment(
        encrypted_details=vault.encrypt_item({"address": details, "token": token}),
        guest_digest=hash_token(token) if token else None,
        zone=info["zone"],
        tax_bps=info["tax_bps"],
        return_days=info["return_days"],
        shipping_method_id=info.get("method_id"),
        shipping_method_name=info.get("method_name"),
        shipping_snapshot=snap if clean_groups else None,
        postal_verification_status=verification_status,
        cod_fee_irr=cod_fee_irr,
    )


def public_details(shipment: Shipment | None) -> dict | None:
    if not shipment:
        return None
    raw = vault.decrypt_item(shipment.encrypted_details)["address"]
    # Keep string-typed values consistent with ShipmentOut while exposing optional fields safely
    address = {k: ("" if v is None else str(v)) for k, v in raw.items() if k != "is_recipient_self"}
    return dict(
        address=address,
        guest=bool(shipment.guest_digest),
        zone=shipment.zone,
        tax_bps=shipment.tax_bps,
        return_days=shipment.return_days,
        shipping_method_id=shipment.shipping_method_id,
        shipping_method_name=shipment.shipping_method_name,
        shipping_snapshot=shipment.shipping_snapshot,
        postal_verification_status=shipment.postal_verification_status,
        cod_fee_irr=shipment.cod_fee_irr or 0,
    )


async def guest_identity(session: AsyncSession, token: str) -> User:
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        raise HTTPException(400, "A private guest key is required")
    guest_id = str(UUID(hash_token("guest:" + token)[:32]))
    insert = sqlite_insert if session.get_bind().dialect.name == "sqlite" else pg_insert
    await session.execute(insert(User).values(
        id=guest_id, is_active=False, referral_code=referral.generate_referral_code(),
    ).on_conflict_do_nothing(index_elements=[User.id]))
    user = await session.get(User, guest_id)
    if user.is_active or user.email or user.password_hash:
        raise HTTPException(409, "Invalid guest identity")
    return user


async def authorized(
    session: AsyncSession, order_id: str, token: str | None, signed_in: User | None,
) -> User:
    if token and re.fullmatch(r"[a-f0-9]{64}", token):
        order = await session.get(Order, order_id)
        shipment = order.shipment if order else None
        if shipment and shipment.guest_digest and hmac.compare_digest(shipment.guest_digest, hash_token(token)):
            created = order.created_at.replace(tzinfo=UTC)
            expires = created + timedelta(days=180)
            for line in order.lines:
                if line.delivered_at:
                    expires = max(expires, line.delivered_at.replace(tzinfo=UTC) + timedelta(days=shipment.return_days + 30))
            if expires > datetime.now(UTC):
                return await session.get(User, order.user_id)
    if signed_in:
        return signed_in
    raise HTTPException(401, "Order authentication required")


async def order_user(
    request: Request, order_id: str, user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_session),
) -> User:
    return await authorized(session, order_id, request.headers.get("x-guest-token"), user)


def notify(session: AsyncSession, order: Order, event: str) -> None:
    saved = vault.decrypt_item(order.shipment.encrypted_details)
    token = saved["token"]
    address = saved["address"]
    base = get_settings().frontend_url.rstrip("/")
    url = f"{base}/guest#{order.id}.{token}" if token else f"{base}/orders/{order.id}"
    email = address.get("email") or None
    phone = address.get("phone") or None
    tracking = next(
        (line.tracking for line in order.lines if line.tracking), ""
    )
    carrier = next(
        (line.carrier for line in order.lines if line.carrier), ""
    )
    notifications.enqueue(
        session,
        "shipping_update",
        {
            "order_id": order.id,
            "event": event,
            "url": url,
            "recipient": email or "",
            "phone": phone or "",
            "tracking": tracking,
            "carrier": carrier,
            "track_url": f"{base}/track",
        },
    )


def summarize(order: Order, now: datetime) -> None:
    remaining = [row for row in order.lines if not row.refunded_at]
    if not remaining:
        order.status = "refunded"
    elif len(remaining) != len(order.lines):
        order.status = "partially_refunded"
    elif any(row.status == "processing" for row in remaining):
        order.status = "partially_shipped" if any(row.shipped_at for row in remaining) else "processing"
    elif any(row.status in {"shipped", "replacement_shipped"} for row in remaining):
        order.status = "shipped"
    elif any(row.status in {"return_requested", "return_approved", "returned"} for row in remaining):
        order.status = "return_pending"
    else:
        order.status = "delivered"
    if remaining and all(row.delivered_at for row in remaining) and not order.delivered_at:
        order.delivered_at = now
