"""Admin carrier management, encrypted credentials, printable labels & customer parcel tracking."""

from __future__ import annotations

import hmac
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import permissions_for, require_permissions
from app.core.jalali import to_latin_digits
from app.core.money import MAX_IRR
from app.core.url_safety import validate_external_base_url
from app.models import Order, User
from app.models.phase3 import CarrierShipment, ProviderCredential
from app.services import audit, shipping, sms, vault
from app.services.carriers import (
    CARRIER_LABELS_FA,
    STATUS_LABELS_FA,
    CarrierAddress,
    CarrierError,
    CarrierParcel,
)
from app.services.carriers import service as carrier_service
from app.services.preferences import preferences

router = APIRouter(tags=["carriers"])
Session = Annotated[AsyncSession, Depends(get_session)]
Fulfiller = Annotated[User, Depends(require_permissions("orders"))]
Manager = Annotated[User, Depends(require_permissions("settings"))]
Finance = Annotated[User, Depends(require_permissions("orders", "finance"))]


class CredentialIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    secrets: dict[str, str | bool] = Field(min_length=1, max_length=12)


class QuoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    carrier_code: Literal["manual", "tipax", "iran_post"]
    order_id: str | None = Field(default=None, max_length=36)
    origin_id: str | None = Field(default=None, max_length=48)
    destination_province: str = Field(default="تهران", max_length=80)
    destination_city: str = Field(default="تهران", max_length=80)
    destination_postal: str = Field(default="1476685461", max_length=20)
    weight_g: int = Field(default=500, ge=1, le=200_000)
    dimensions_mm: list[int] | None = Field(default=None, min_length=3, max_length=3)
    value_irr: int = Field(default=0, ge=0, le=MAX_IRR)
    cod_amount_irr: int = Field(default=0, ge=0, le=MAX_IRR)
    service_type: str = Field(default="standard", max_length=48)


class CreateShipmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    order_id: str = Field(min_length=1, max_length=36)
    carrier_code: Literal["manual", "tipax", "iran_post"] = "manual"
    direction: Literal["outbound", "return"] = "outbound"
    line_ids: list[str] = Field(min_length=1, max_length=500)
    service_type: str = Field(default="standard", max_length=48)
    origin_id: str | None = Field(default=None, max_length=48)
    tracking_hint: str | None = Field(default=None, max_length=100)
    weight_g: int | None = Field(default=None, ge=1, le=200_000)
    dimensions_mm: list[int] | None = Field(default=None, min_length=3, max_length=3)


class StatusUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    status: Literal[
        "created",
        "picked_up",
        "in_transit",
        "out_for_delivery",
        "delivered",
        "failed_attempt",
        "returned_to_sender",
        "cancelled",
    ] | None = None
    sync: bool = False
    location: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=300)


class ReconcileIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    billed_fee_irr: int = Field(ge=0, le=MAX_IRR)
    note: str = Field(min_length=2, max_length=300)


class PublicTrackIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    tracking_number: str = Field(min_length=3, max_length=100)
    phone_or_postal: str = Field(min_length=5, max_length=28)


def _require_physical() -> None:
    if "physical" not in get_settings().store.commerce.fulfillments:
        raise HTTPException(404, "Not found")


@router.get("/admin/carriers/status")
async def carrier_status(db: Session, actor: Fulfiller):
    _require_physical()
    prefs = await preferences(db)
    checks = []
    for code in ("manual", "tipax", "iran_post"):
        adapter = await carrier_service.resolve_adapter(db, code)
        info = await adapter.health_check()
        info["enabled"] = code in prefs.carriers.enabled_carriers
        checks.append(info)
    pending = await db.scalar(
        select(func.count(CarrierShipment.id)).where(CarrierShipment.status == "submission_failed")
    )
    unreconciled = await db.scalar(
        select(func.count(CarrierShipment.id)).where(
            CarrierShipment.status.in_(("delivered", "returned_to_sender")),
            CarrierShipment.reconciled_at.is_(None),
        )
    )
    return {
        "carriers": checks,
        "default_carrier": prefs.carriers.default_carrier,
        "failed_submissions": pending or 0,
        "unreconciled_count": unreconciled or 0,
        "origins": [o.model_dump(mode="json") for o in prefs.carriers.origins],
    }


@router.put("/admin/carriers/credentials/{provider}")
async def save_credentials(
    provider: Literal["tipax", "iran_post", "gnaf", "sms"],
    payload: CredentialIn,
    db: Session,
    actor: Manager,
):
    settings = get_settings()
    if provider == "sms":
        if "sms" not in settings.store.features:
            raise HTTPException(404, "Not found")
    else:
        _require_physical()
    allowed_keys = {
        "tipax": {"username", "password", "api_key", "sandbox", "base_url"},
        "iran_post": {"base_url", "api_key", "username", "password", "contract_id", "shop_id"},
        "gnaf": {"base_url", "api_key"},
        "sms": {"api_key", "sender", "template"},
    }[provider]
    bad = set(payload.secrets.keys()) - allowed_keys
    if bad:
        raise HTTPException(422, f"فیلدهای غیرمجاز: {', '.join(sorted(bad))}")
    cleaned = dict(payload.secrets)
    if "base_url" in cleaned and str(cleaned["base_url"]).strip():
        if "staff" not in permissions_for(actor):
            raise HTTPException(403, "تغییر نشانی پایه سرویس فقط توسط مالک فروشگاه مجاز است")
        allowed_hosts = {"omapi.tipax.ir", "omtestapi.tipax.ir"} if provider == "tipax" else None
        try:
            cleaned["base_url"] = validate_external_base_url(
                str(cleaned["base_url"]),
                require_https=settings.is_production,
                allowed_hosts=allowed_hosts,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    encrypted = vault.encrypt_item(cleaned)
    existing = await db.get(ProviderCredential, provider)
    if existing:
        existing.encrypted_secrets = encrypted
        existing.updated_by = actor.id
        existing.updated_at = datetime.now(UTC)
    else:
        db.add(
            ProviderCredential(
                provider=provider,
                encrypted_secrets=encrypted,
                updated_by=actor.id,
                updated_at=datetime.now(UTC),
            )
        )
    audit.log(db, actor.id, "provider_credentials_updated", entity="provider", entity_id=provider)
    await db.commit()
    return {"ok": True, "provider": provider}


@router.post("/admin/carriers/quote")
async def quote_carrier(payload: QuoteIn, db: Session, actor: Fulfiller):
    _require_physical()
    origin = await carrier_service.resolve_origin(db, payload.origin_id)
    dest_province = payload.destination_province
    dest_city = payload.destination_city
    dest_postal = payload.destination_postal
    weight_g = payload.weight_g
    dims = tuple(payload.dimensions_mm) if payload.dimensions_mm else None
    if payload.order_id:
        order = await db.get(Order, payload.order_id)
        if not order or not order.shipment:
            raise HTTPException(404, "سفارش فیزیکی پیدا نشد")
        addr = shipping.public_details(order.shipment)["address"]
        dest_province = addr.get("region") or dest_province
        dest_city = addr.get("city") or dest_city
        dest_postal = addr.get("postal") or dest_postal
        weight_g, _, est_dims = await carrier_service.estimate_parcel_metrics(
            db, order, [line.id for line in order.lines if line.fulfillment == "physical"]
        )
        dims = tuple(est_dims) if est_dims else dims
    adapter = await carrier_service.resolve_adapter(db, payload.carrier_code)
    try:
        quote = await adapter.quote_shipment(
            CarrierAddress(
                name=origin.sender_name,
                phone=origin.phone,
                province=origin.province,
                city=origin.city,
                street=origin.street,
                postal=origin.postal,
            ),
            CarrierAddress(
                name="گیرنده",
                phone="09120000000",
                province=dest_province,
                city=dest_city,
                street="آدرس مقصد",
                postal=dest_postal,
            ),
            CarrierParcel(
                weight_g=weight_g,
                dimensions_mm=dims,  # type: ignore[arg-type]
                value_irr=payload.value_irr,
                cod_amount_irr=payload.cod_amount_irr,
                service_type=payload.service_type,
            ),
        )
    except CarrierError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {
        "carrier_code": quote.carrier_code,
        "service_type": quote.service_type,
        "fee_irr": quote.fee_irr,
        "estimated_days_min": quote.estimated_days_min,
        "estimated_days_max": quote.estimated_days_max,
        "currency": quote.currency,
    }


@router.get("/admin/carriers/shipments")
async def list_shipments(
    db: Session,
    actor: Fulfiller,
    order_id: str | None = Query(default=None, max_length=36),
    carrier_code: str | None = Query(default=None, max_length=32),
    status: str | None = Query(default=None, max_length=32),
    unreconciled: bool = False,
    page: int = Query(default=1, ge=1, le=10000),
):
    stmt = select(CarrierShipment).order_by(CarrierShipment.created_at.desc())
    if order_id:
        stmt = stmt.where(CarrierShipment.order_id == order_id)
    if carrier_code:
        stmt = stmt.where(CarrierShipment.carrier_code == carrier_code)
    if status:
        stmt = stmt.where(CarrierShipment.status == status)
    if unreconciled:
        stmt = stmt.where(CarrierShipment.reconciled_at.is_(None))
    rows = list(await db.scalars(stmt.offset((page - 1) * 20).limit(21)))
    return {
        "items": [carrier_service.serialize_shipment(row) for row in rows[:20]],
        "more": len(rows) > 20,
    }


@router.post("/admin/carriers/shipments", status_code=201)
async def create_shipment(
    payload: CreateShipmentIn,
    db: Session,
    actor: Fulfiller,
    idempotency_key: str = Header(min_length=8, max_length=128),
):
    order = await db.get(Order, payload.order_id)
    if not order:
        raise HTTPException(404, "سفارش پیدا نشد")
    try:
        record = await carrier_service.create_carrier_shipment(
            db,
            actor,
            order,
            carrier_code=payload.carrier_code,
            line_ids=payload.line_ids,
            idempotency_key=idempotency_key,
            direction=payload.direction,
            service_type=payload.service_type,
            origin_id=payload.origin_id,
            tracking_hint=payload.tracking_hint,
            weight_g=payload.weight_g,
            dimensions_mm=payload.dimensions_mm,
        )
    except CarrierError as exc:
        code = 409 if exc.code in {"invalid_line_state", "no_shipment"} else 502
        raise HTTPException(code, str(exc)) from exc
    return carrier_service.serialize_shipment(record)


@router.post("/admin/carriers/shipments/{shipment_id}/status")
async def update_shipment_status(
    shipment_id: str,
    payload: StatusUpdateIn,
    db: Session,
    actor: Fulfiller,
):
    record = await db.get(CarrierShipment, shipment_id, with_for_update=True)
    if not record:
        raise HTTPException(404, "مرسوله پیدا نشد")
    if payload.sync:
        ok = await carrier_service.sync_shipment(db, record)
        await db.commit()
        return {"synced": ok, "shipment": carrier_service.serialize_shipment(record)}
    if not payload.status:
        raise HTTPException(422, "وضعیت جدید را انتخاب کنید")
    await carrier_service.apply_tracking_status(
        db,
        record,
        payload.status,
        location=payload.location,
        description=payload.description,
        actor_id=actor.id,
    )
    await db.commit()
    return {"synced": True, "shipment": carrier_service.serialize_shipment(record)}


@router.post("/admin/carriers/shipments/{shipment_id}/cancel")
async def cancel_shipment(shipment_id: str, db: Session, actor: Fulfiller):
    record = await db.get(CarrierShipment, shipment_id, with_for_update=True)
    if not record:
        raise HTTPException(404, "مرسوله پیدا نشد")
    if record.status in {"delivered", "cancelled"}:
        raise HTTPException(409, "این مرسوله قابل لغو نیست")
    adapter = await carrier_service.resolve_adapter(db, record.carrier_code)
    if record.external_shipment_id and adapter.is_configured():
        try:
            await adapter.cancel_shipment(record.external_shipment_id, record.tracking_number)
        except CarrierError as exc:
            raise HTTPException(502, str(exc)) from exc
    await carrier_service.apply_tracking_status(
        db, record, "cancelled", description="لغو مرسوله توسط همکار", actor_id=actor.id
    )
    await db.commit()
    return carrier_service.serialize_shipment(record)


@router.get("/admin/carriers/shipments/{shipment_id}/label", response_class=HTMLResponse)
async def shipment_label(shipment_id: str, db: Session, actor: Fulfiller):
    record = await db.get(CarrierShipment, shipment_id)
    if not record:
        raise HTTPException(404, "مرسوله پیدا نشد")
    html = await carrier_service.render_label_html(db, record)
    return HTMLResponse(html, headers={"Cache-Control": "private, no-store"})


@router.post("/admin/carriers/shipments/{shipment_id}/reconcile")
async def reconcile_shipment(
    shipment_id: str,
    payload: ReconcileIn,
    db: Session,
    actor: Finance,
):
    record = await db.get(CarrierShipment, shipment_id, with_for_update=True)
    if not record:
        raise HTTPException(404, "مرسوله پیدا نشد")
    record.billed_fee_irr = payload.billed_fee_irr
    record.reconciled_at = datetime.now(UTC)
    record.reconciled_by = actor.id
    record.reconciliation_note = payload.note
    audit.log(
        db,
        actor.id,
        "carrier_shipment_reconciled",
        entity="carrier_shipment",
        entity_id=record.id,
        meta={"billed_fee_irr": payload.billed_fee_irr, "quoted_fee_irr": record.quoted_fee_irr},
    )
    await db.commit()
    return carrier_service.serialize_shipment(record)


@router.get("/orders/{order_id}/tracking")
async def order_tracking(
    order_id: str,
    db: Session,
    user: User = Depends(shipping.order_user),
):
    order = await db.get(Order, order_id)
    if not order or (order.user_id != user.id and "orders" not in permissions_for(user)):
        raise HTTPException(404, "سفارش پیدا نشد")
    rows = list(
        await db.scalars(
            select(CarrierShipment)
            .where(CarrierShipment.order_id == order_id)
            .order_by(CarrierShipment.created_at.desc())
        )
    )
    items = [carrier_service.serialize_shipment(r) for r in rows]
    # Include fallback line-level tracking when shipped without a CarrierShipment record
    if not items and order.shipment:
        seen: set[str] = set()
        for line in order.lines:
            if line.tracking and line.tracking not in seen:
                seen.add(line.tracking)
                items.append(
                    {
                        "id": f"line-{line.id}",
                        "order_id": order.id,
                        "carrier_code": "manual",
                        "carrier_label": line.carrier or "ارسال فروشگاهی",
                        "direction": "outbound",
                        "tracking_number": line.tracking,
                        "status": "delivered" if line.delivered_at else "in_transit",
                        "status_label": STATUS_LABELS_FA["delivered" if line.delivered_at else "in_transit"],
                        "tracking_events": [
                            {
                                "at": (line.delivered_at or line.shipped_at or order.created_at).isoformat(),
                                "status": "delivered" if line.delivered_at else "shipped",
                                "location": "",
                                "description": "تحویل داده شده" if line.delivered_at else "ارسال شده",
                            }
                        ],
                    }
                )
    return {
        "order_id": order.id,
        "shipping_method_name": order.shipment.shipping_method_name if order.shipment else None,
        "shipping_snapshot": order.shipment.shipping_snapshot if order.shipment else None,
        "shipments": items,
    }


@router.post("/shipments/track")
async def public_track(payload: PublicTrackIn, request: Request, db: Session):
    """Public rate-limited parcel tracking. Requires matching phone OR postal code; hides street PII."""
    _require_physical()
    ip = request.client.host if request.client else "unknown"
    tracking = payload.tracking_number.strip()
    if (
        await cache.incr(f"shipments:track:ip:{ip}", 60) > 15
        or await cache.incr(f"shipments:track:num:{tracking}", 300) > 20
    ):
        raise HTTPException(429, "تعداد درخواست‌های پیگیری زیاد است؛ کمی صبر کنید")
    verifier = to_latin_digits(payload.phone_or_postal).replace(" ", "").replace("-", "")
    norm_phone = None
    try:
        norm_phone = sms.normalize_iran_phone(verifier)
    except ValueError:
        pass

    record = await db.scalar(
        select(CarrierShipment).where(CarrierShipment.tracking_number == tracking)
    )
    if record:
        dest = vault.decrypt_item(record.destination_encrypted) if record.destination_encrypted else {}
        stored_phone = str(dest.get("phone") or "").replace(" ", "").replace("-", "")
        stored_postal = to_latin_digits(str(dest.get("postal") or "")).replace(" ", "").replace("-", "")
        phone_ok = bool(norm_phone and stored_phone and hmac.compare_digest(norm_phone, stored_phone))
        raw_phone_ok = bool(verifier and stored_phone and hmac.compare_digest(verifier, stored_phone))
        postal_ok = bool(verifier and stored_postal and hmac.compare_digest(verifier, stored_postal))
        if not (phone_ok or raw_phone_ok or postal_ok):
            raise HTTPException(404, "مرسوله‌ای با این مشخصات یافت نشد")
        order = await db.get(Order, record.order_id)
        estimate = None
        if order and order.shipment and isinstance(order.shipment.shipping_snapshot, dict):
            estimate = order.shipment.shipping_snapshot.get("estimate_label")
        return {
            "tracking_number": record.tracking_number,
            "carrier_code": record.carrier_code,
            "carrier_label": CARRIER_LABELS_FA.get(record.carrier_code, record.carrier_code),
            "status": record.status,
            "status_label": STATUS_LABELS_FA.get(record.status, record.status),
            "destination_city": dest.get("city") or "",
            "destination_province": dest.get("region") or "",
            "estimate_label": estimate,
            "events": list(record.tracking_events or []),
            "shipped_at": record.shipped_at,
            "delivered_at": record.delivered_at,
        }
    raise HTTPException(404, "مرسوله‌ای با این مشخصات یافت نشد")
