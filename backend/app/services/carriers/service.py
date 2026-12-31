"""Carrier resolution, idempotent submission, tracking sync, retry backoff, labels & reconciliation."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.jalali import fa_digits, format_iran_address, format_jalali, format_toman_fa
from app.core.url_safety import validate_external_base_url
from app.models import Order, Plan, User
from app.models.phase3 import CarrierShipment, ProviderCredential
from app.services import audit, industry, shipping, vault
from app.services.carriers.barcode_svg import render_code128_svg
from app.services.carriers.base import (
    CARRIER_LABELS_FA,
    STATUS_LABELS_FA,
    CarrierAdapter,
    CarrierAddress,
    CarrierError,
    CarrierParcel,
)
from app.services.carriers.iran_post import IranPostCarrierAdapter
from app.services.carriers.manual import ManualCarrierAdapter
from app.services.carriers.tipax import TipaxCarrierAdapter
from app.services.preferences import OriginAddress, preferences

logger = logging.getLogger(__name__)

_adapter_overrides: dict[str, CarrierAdapter] = {}
ACTIVE_SYNC_STATUSES = ("created", "picked_up", "in_transit", "out_for_delivery", "failed_attempt")
MAX_SYNC_ATTEMPTS = 5


def set_adapter_override(carrier_code: str, adapter: CarrierAdapter | None) -> None:
    """Install a deterministic fixture adapter during tests."""
    if adapter is None:
        _adapter_overrides.pop(carrier_code, None)
    else:
        _adapter_overrides[carrier_code] = adapter


def clear_adapter_overrides() -> None:
    _adapter_overrides.clear()


async def _load_secrets(session: AsyncSession, provider: str) -> dict[str, Any]:
    row = await session.get(ProviderCredential, provider)
    if not row or not row.encrypted_secrets:
        return {}
    try:
        return vault.decrypt_item(row.encrypted_secrets)
    except Exception:  # noqa: BLE001
        logger.warning("Failed to decrypt provider credentials for %s", provider)
        return {}


async def resolve_adapter(session: AsyncSession, carrier_code: str) -> CarrierAdapter:
    if carrier_code in _adapter_overrides:
        return _adapter_overrides[carrier_code]
    settings = get_settings()
    if carrier_code == "manual":
        return ManualCarrierAdapter()
    secrets = await _load_secrets(session, carrier_code)
    if carrier_code == "tipax":
        db_base = str(secrets.get("base_url") or "").strip()
        if db_base:
            # Never pair a DB-overridden base_url with environment credentials.
            base_url = validate_external_base_url(
                db_base,
                require_https=settings.is_production,
                allowed_hosts={"omapi.tipax.ir", "omtestapi.tipax.ir"},
            )
            username = str(secrets.get("username") or "")
            password = str(secrets.get("password") or "")
            api_key = str(secrets.get("api_key") or "")
        else:
            base_url = settings.tipax_base_url
            username = str(secrets.get("username") or settings.tipax_username)
            password = str(secrets.get("password") or settings.tipax_password)
            api_key = str(secrets.get("api_key") or settings.tipax_api_key)
        return TipaxCarrierAdapter(
            username=username,
            password=password,
            api_key=api_key,
            sandbox=bool(secrets["sandbox"]) if "sandbox" in secrets else settings.tipax_sandbox,
            base_url=base_url,
        )
    if carrier_code == "iran_post":
        db_base = str(secrets.get("base_url") or "").strip()
        if db_base:
            base_url = validate_external_base_url(db_base, require_https=settings.is_production)
            api_key = str(secrets.get("api_key") or "")
            username = str(secrets.get("username") or "")
            password = str(secrets.get("password") or "")
        else:
            base_url = settings.iran_post_base_url
            api_key = str(secrets.get("api_key") or settings.iran_post_api_key)
            username = str(secrets.get("username") or settings.iran_post_username)
            password = str(secrets.get("password") or settings.iran_post_password)
        return IranPostCarrierAdapter(
            base_url=base_url,
            api_key=api_key,
            username=username,
            password=password,
            contract_id=str(secrets.get("contract_id") or settings.iran_post_contract_id),
            shop_id=str(secrets.get("shop_id") or settings.iran_post_shop_id),
        )
    raise CarrierError(f"حامل ناشناخته: {carrier_code}", code="unknown_carrier")


async def resolve_origin(session: AsyncSession, origin_id: str | None = None) -> OriginAddress:
    prefs = await preferences(session)
    origins = prefs.carriers.origins
    if origin_id:
        match = next((o for o in origins if o.id == origin_id), None)
        if match:
            return match
    default = next((o for o in origins if o.is_default), None) or (origins[0] if origins else None)
    if default:
        return default
    return OriginAddress(
        id="default",
        name=prefs.name,
        warehouse_id="main",
        sender_name=prefs.legal_name or prefs.name,
        phone=prefs.phone or "02100000000",
        province="تهران",
        city="تهران",
        street=prefs.address or "انبار مرکزی فروشگاه",
        building_number="",
        postal="1476685461",
        is_default=True,
    )


def _to_carrier_address(data: dict[str, Any]) -> CarrierAddress:
    return CarrierAddress(
        name=str(data.get("name") or data.get("sender_name") or ""),
        phone=str(data.get("phone") or ""),
        province=str(data.get("province") or data.get("region") or ""),
        city=str(data.get("city") or ""),
        street=str(data.get("street") or ""),
        postal=str(data.get("postal") or ""),
        building_number=str(data.get("building_number") or ""),
        unit=str(data.get("unit") or ""),
        notes=str(data.get("delivery_instructions") or data.get("notes") or ""),
    )


async def estimate_parcel_metrics(
    session: AsyncSession, order: Order, line_ids: list[str]
) -> tuple[int, int, list[int] | None]:
    policy = await shipping.active_rules(session)
    default_weight = policy.default_weight_g if policy else 500
    divisor = policy.volumetric_divisor if policy else 6000
    selected = [line for line in order.lines if line.id in line_ids]
    plan_ids = {line.plan_id for line in selected}
    plans = {
        p.id: p for p in await session.scalars(select(Plan).where(Plan.id.in_(plan_ids)))
    } if plan_ids else {}
    actual_total = 0
    vol_total = 0
    max_dims: list[int] | None = None
    for line in selected:
        plan = plans.get(line.plan_id)
        w = (plan.weight_g if plan and plan.weight_g else default_weight)
        actual_total += w
        if plan and plan.dimensions_mm and len(plan.dimensions_mm) == 3:
            length, width, height = plan.dimensions_mm
            vol = shipping.volumetric_weight_g([length, width, height], divisor)
            vol_total += vol
            if max_dims is None:
                max_dims = [int(length), int(width), int(height)]
            else:
                max_dims = [max(max_dims[0], int(length)), max(max_dims[1], int(width)), max_dims[2] + int(height)]
    return max(1, actual_total), vol_total, max_dims


async def create_carrier_shipment(
    session: AsyncSession,
    actor: User,
    order: Order,
    *,
    carrier_code: str,
    line_ids: list[str],
    idempotency_key: str,
    direction: str = "outbound",
    service_type: str = "standard",
    origin_id: str | None = None,
    tracking_hint: str | None = None,
    weight_g: int | None = None,
    dimensions_mm: list[int] | None = None,
) -> CarrierShipment:
    # Idempotency check under row lock
    existing = await session.scalar(
        select(CarrierShipment)
        .where(CarrierShipment.idempotency_key == idempotency_key)
        .with_for_update()
    )
    if existing:
        return existing

    if not order.shipment:
        raise CarrierError("این سفارش ارسال فیزیکی ندارد", code="no_shipment")
    lines = [line for line in order.lines if line.id in line_ids and line.fulfillment == "physical"]
    if len(lines) != len(set(line_ids)) or not lines:
        raise CarrierError("ردیف‌های انتخاب‌شده معتبر نیستند", code="invalid_lines")
    if direction == "outbound" and any(line.status != "processing" for line in lines):
        raise CarrierError("فقط کالاهای در حال آماده‌سازی قابل ارسال هستند", code="invalid_line_state")
    if direction == "outbound":
        for line in lines:
            await industry.require_dispatchable(session, line)
    if direction == "return" and any(
        line.status not in {"return_approved", "delivered"} for line in lines
    ):
        raise CarrierError("فقط کالاهای دارای مرجوعی تأییدشده قابل ثبت برگشت هستند", code="invalid_line_state")

    origin = await resolve_origin(session, origin_id)
    dest_dict = shipping.public_details(order.shipment)["address"]
    est_weight, est_vol, est_dims = await estimate_parcel_metrics(session, order, line_ids)
    final_weight = weight_g if weight_g and weight_g > 0 else est_weight
    final_dims = dimensions_mm if dimensions_mm and len(dimensions_mm) == 3 else est_dims
    final_vol = (
        shipping.volumetric_weight_g(final_dims, 6000) if final_dims else est_vol
    )

    cod_amount = 0
    if direction == "outbound" and order.payment_method == "cod" and not order.paid_at:
        cod_amount = sum(line.amount for line in lines)

    now = datetime.now(UTC)
    record = CarrierShipment(
        order_id=order.id,
        carrier_code=carrier_code,
        direction=direction,
        idempotency_key=idempotency_key,
        status="pending",
        line_ids=list(dict.fromkeys(line_ids)),
        origin_snapshot=origin.model_dump(mode="json"),
        destination_encrypted=vault.encrypt_item(dest_dict),
        weight_g=final_weight,
        volumetric_weight_g=final_vol,
        dimensions_mm=final_dims,
        cod_amount_irr=cod_amount,
        service_type=service_type,
        tracking_events=[],
        created_at=now,
        updated_at=now,
    )
    session.add(record)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        existing = await session.scalar(
            select(CarrierShipment).where(CarrierShipment.idempotency_key == idempotency_key)
        )
        if existing:
            return existing
        raise

    adapter = await resolve_adapter(session, carrier_code)
    parcel = CarrierParcel(
        weight_g=max(final_weight, final_vol),
        dimensions_mm=tuple(final_dims) if final_dims else None,  # type: ignore[arg-type]
        value_irr=sum(line.amount_irr for line in lines),
        cod_amount_irr=cod_amount,
        service_type=service_type,
        description=f"سفارش {order.id[:8]} ({len(lines)} قلم)",
        idempotency_key=idempotency_key,
        tracking_hint=tracking_hint,
        direction="return" if direction == "return" else "outbound",
    )
    origin_addr = _to_carrier_address(origin.model_dump())
    dest_addr = _to_carrier_address(dest_dict)
    try:
        if direction == "return":
            result = await adapter.create_return_shipment(origin_addr, dest_addr, parcel)
        else:
            result = await adapter.create_shipment(origin_addr, dest_addr, parcel)
    except CarrierError as exc:
        record.attempts += 1
        record.last_error = str(exc)[:400]
        record.status = "submission_failed"
        record.next_retry_at = (
            now + timedelta(minutes=2 ** min(record.attempts, 5)) if exc.retryable else None
        )
        record.updated_at = now
        audit.log(
            session,
            actor.id,
            "carrier_shipment_failed",
            entity="carrier_shipment",
            entity_id=record.id,
            meta={"carrier": carrier_code, "error": str(exc)[:200]},
        )
        await session.commit()
        raise

    record.external_shipment_id = result.external_shipment_id
    record.tracking_number = result.tracking_number
    record.quoted_fee_irr = result.quoted_fee_irr
    record.status = result.status
    record.shipped_at = now if direction == "outbound" else None
    record.tracking_events = [
        {
            "at": now.isoformat(),
            "status": result.status,
            "location": origin.city,
            "description": f"ثبت مرسوله نزد {CARRIER_LABELS_FA.get(carrier_code, carrier_code)}",
        }
    ]
    record.updated_at = now

    if direction == "outbound":
        carrier_label = CARRIER_LABELS_FA.get(carrier_code, carrier_code)
        for line in lines:
            line.carrier = carrier_label
            line.tracking = result.tracking_number
            line.shipped_at = now
            line.status = "shipped"
        shipping.summarize(order, now)
        shipping.notify(session, order, "shipped")

    audit.log(
        session,
        actor.id,
        "carrier_shipment_created",
        entity="carrier_shipment",
        entity_id=record.id,
        meta={
            "order_id": order.id,
            "carrier": carrier_code,
            "direction": direction,
            "tracking": result.tracking_number,
        },
    )
    await session.commit()
    return record


async def apply_tracking_status(
    session: AsyncSession,
    shipment: CarrierShipment,
    new_status: str,
    *,
    location: str = "",
    description: str = "",
    events: list[dict[str, str]] | None = None,
    actor_id: str | None = None,
) -> CarrierShipment:
    now = datetime.now(UTC)
    shipment.status = new_status
    shipment.updated_at = now
    if events:
        shipment.tracking_events = events
    else:
        shipment.tracking_events = [
            *list(shipment.tracking_events or []),
            {
                "at": now.isoformat(),
                "status": new_status,
                "location": location,
                "description": description or STATUS_LABELS_FA.get(new_status, new_status),
            },
        ]
    terminal_statuses = {"delivered", "returned_to_sender", "cancelled"}
    if shipment.status in terminal_statuses and new_status != shipment.status:
        return shipment
    order = await session.get(Order, shipment.order_id, with_for_update=True)
    if order and shipment.direction == "outbound":
        lines = [line for line in order.lines if line.id in set(shipment.line_ids or [])]
        if new_status == "delivered" and not shipment.delivered_at:
            shipment.delivered_at = now
            # For COD orders still unpaid, leave final delivery confirmation until collection
            # unless staff already settled payment.
            if order.payment_method != "cod" or order.paid_at:
                for line in lines:
                    if line.status == "shipped":
                        line.status = "delivered"
                        line.delivered_at = now
                shipping.summarize(order, now)
                shipping.notify(session, order, "delivered")
        elif new_status in {"picked_up", "in_transit", "out_for_delivery"} and not shipment.shipped_at:
            shipment.shipped_at = now
    if new_status == "cancelled" and not shipment.cancelled_at:
        shipment.cancelled_at = now
    if actor_id:
        audit.log(
            session,
            actor_id,
            "carrier_status_updated",
            entity="carrier_shipment",
            entity_id=shipment.id,
            meta={"status": new_status},
        )
    return shipment


async def sync_shipment(session: AsyncSession, shipment: CarrierShipment) -> bool:
    if not shipment.tracking_number or shipment.carrier_code == "manual":
        return False
    adapter = await resolve_adapter(session, shipment.carrier_code)
    if not adapter.is_configured():
        return False
    now = datetime.now(UTC)
    try:
        snapshot = await adapter.track_shipment(shipment.tracking_number, shipment.external_shipment_id)
    except CarrierError as exc:
        shipment.attempts += 1
        shipment.last_error = str(exc)[:400]
        if shipment.attempts < MAX_SYNC_ATTEMPTS:
            shipment.next_retry_at = now + timedelta(minutes=2 ** shipment.attempts)
        else:
            shipment.next_retry_at = None
        shipment.updated_at = now
        return False
    shipment.last_error = None
    shipment.next_retry_at = None
    shipment.attempts = 0
    await apply_tracking_status(
        session,
        shipment,
        snapshot.status,
        events=[ev.to_dict() for ev in snapshot.events] if snapshot.events else None,
    )
    return True


async def sync_active_shipments(session: AsyncSession, limit: int = 30) -> int:
    """Periodic worker task to synchronize tracking milestones for active external carrier shipments."""
    now = datetime.now(UTC)
    ids = list(
        await session.scalars(
            select(CarrierShipment.id)
            .where(
                CarrierShipment.carrier_code != "manual",
                CarrierShipment.status.in_(ACTIVE_SYNC_STATUSES),
                CarrierShipment.tracking_number.is_not(None),
                CarrierShipment.attempts < MAX_SYNC_ATTEMPTS,
                (CarrierShipment.next_retry_at.is_(None)) | (CarrierShipment.next_retry_at <= now),
            )
            .order_by(CarrierShipment.updated_at)
            .limit(limit)
        )
    )
    updated = 0
    for shipment_id in ids:
        try:
            row = await session.get(CarrierShipment, shipment_id, with_for_update=True)
            if not row or row.attempts >= MAX_SYNC_ATTEMPTS or row.status not in ACTIVE_SYNC_STATUSES:
                await session.rollback()
                continue
            changed = await sync_shipment(session, row)
            await session.commit()
            if changed:
                updated += 1
        except Exception:  # noqa: BLE001
            await session.rollback()
            logger.exception("Carrier tracking sync failed for shipment %s", shipment_id)
    return updated


async def render_label_html(session: AsyncSession, shipment: CarrierShipment) -> str:
    prefs = await preferences(session)
    origin = shipment.origin_snapshot or {}
    dest = vault.decrypt_item(shipment.destination_encrypted) if shipment.destination_encrypted else {}
    tracking = shipment.tracking_number or shipment.id[:12].upper()
    barcode = render_code128_svg(tracking, height=62, module_width=2, show_text=True)
    carrier_fa = CARRIER_LABELS_FA.get(shipment.carrier_code, shipment.carrier_code)
    issued = format_jalali(shipment.created_at, get_settings().store.timezone, include_time=True)
    cod_banner = (
        f'<div class="cod-box">پرداخت در محل (قابل دریافت): '
        f"<strong>{escape(format_toman_fa(shipment.cod_amount_irr))}</strong></div>"
        if shipment.cod_amount_irr > 0
        else '<div class="prepaid-box">پیش‌پرداخت شده (مبلغ قابل دریافت: ۰)</div>'
    )
    direction_badge = "مرسوله مرجوعی" if shipment.direction == "return" else "مرسوله خروجی"
    dims = (
        f"{fa_digits(' × '.join(str(d) for d in shipment.dimensions_mm))} میلی‌متر"
        if shipment.dimensions_mm
        else "—"
    )
    return (
        '<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8">'
        f"<title>برچسب مرسوله {escape(tracking)}</title>"
        "<style>"
        "body{font-family:Tahoma,'Vazirmatn',sans-serif;margin:0;padding:24px;background:#f4f6f8;color:#111827}"
        ".label{max-width:460px;margin:0 auto;background:#fff;border:2px solid #111827;border-radius:10px;padding:18px}"
        ".top{display:flex;justify-content:space-between;align-items:center;border-bottom:2px solid #111827;padding-bottom:10px}"
        ".badge{background:#111827;color:#fff;padding:4px 10px;border-radius:6px;font-size:12px}"
        ".sec{border-bottom:1px dashed #9ca3af;padding:10px 0;font-size:13px;line-height:1.8}"
        ".barcode{text-align:center;padding:12px 0;border-bottom:1px dashed #9ca3af}"
        ".cod-box{margin-top:10px;border:2px solid #b45309;background:#fffbeb;padding:10px;text-align:center;font-size:14px;border-radius:6px}"
        ".prepaid-box{margin-top:10px;border:1px solid #047857;background:#ecfdf5;padding:8px;text-align:center;font-size:13px;border-radius:6px}"
        ".meta{display:flex;justify-content:space-between;font-size:12px;margin-top:8px;color:#374151}"
        ".print-btn{display:block;margin:16px auto 0;padding:10px 24px;font-size:14px;cursor:pointer}"
        "@media print{body{background:#fff;padding:0}.print-btn{display:none}}"
        "</style></head><body><div class='label'>"
        f"<div class='top'><div><strong>{escape(prefs.name)}</strong><br><small>{escape(carrier_fa)}</small></div>"
        f"<span class='badge'>{escape(direction_badge)}</span></div>"
        f"<div class='barcode'>{barcode}</div>"
        "<div class='sec'><strong>فرستنده:</strong> "
        f"{escape(str(origin.get('sender_name') or origin.get('name') or prefs.name))} · "
        f"<bdi>{escape(fa_digits(str(origin.get('phone') or '')))}</bdi><br>"
        f"{escape(format_iran_address({'region': origin.get('province', ''), 'city': origin.get('city', ''), 'street': origin.get('street', ''), 'building_number': origin.get('building_number', ''), 'postal': origin.get('postal', '')}))}</div>"
        "<div class='sec'><strong>گیرنده:</strong> "
        f"{escape(str(dest.get('name') or ''))} · "
        f"<bdi>{escape(fa_digits(str(dest.get('phone') or '')))}</bdi><br>"
        f"{escape(format_iran_address(dest))}"
        + (f"<br><small>توضیحات: {escape(str(dest['delivery_instructions']))}</small>" if dest.get("delivery_instructions") else "")
        + "</div>"
        f"{cod_banner}"
        f"<div class='meta'><span>وزن: {escape(fa_digits(shipment.weight_g))} گرم</span><span>ابعاد: {escape(dims)}</span></div>"
        f"<div class='meta'><span>سفارش: <bdi>{escape(shipment.order_id[:8])}</bdi></span><span>تاریخ: {escape(issued)}</span></div>"
        "</div><button class='print-btn' onclick='window.print()'>چاپ برچسب پستی</button></body></html>"
    )


def serialize_shipment(row: CarrierShipment) -> dict[str, Any]:
    return {
        "id": row.id,
        "order_id": row.order_id,
        "carrier_code": row.carrier_code,
        "carrier_label": CARRIER_LABELS_FA.get(row.carrier_code, row.carrier_code),
        "direction": row.direction,
        "external_shipment_id": row.external_shipment_id,
        "tracking_number": row.tracking_number,
        "status": row.status,
        "status_label": STATUS_LABELS_FA.get(row.status, row.status),
        "line_ids": list(row.line_ids or []),
        "weight_g": row.weight_g,
        "volumetric_weight_g": row.volumetric_weight_g,
        "dimensions_mm": row.dimensions_mm,
        "quoted_fee_irr": row.quoted_fee_irr,
        "billed_fee_irr": row.billed_fee_irr,
        "cod_amount_irr": row.cod_amount_irr,
        "cod_collected_at": row.cod_collected_at,
        "cod_collection_ref": row.cod_collection_ref,
        "service_type": row.service_type,
        "tracking_events": list(row.tracking_events or []),
        "attempts": row.attempts,
        "next_retry_at": row.next_retry_at,
        "last_error": row.last_error,
        "reconciled_at": row.reconciled_at,
        "reconciliation_note": row.reconciliation_note,
        "created_at": row.created_at,
        "shipped_at": row.shipped_at,
        "delivered_at": row.delivered_at,
        "cancelled_at": row.cancelled_at,
    }
