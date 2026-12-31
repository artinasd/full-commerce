"""Tipax OM v3 carrier adapter (omapi.tipax.ir / omtestapi.tipax.ir)."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.config import get_settings
from app.services.carriers.base import (
    CarrierAdapter,
    CarrierAddress,
    CarrierCreateResult,
    CarrierError,
    CarrierParcel,
    CarrierQuote,
    TrackingEvent,
    TrackingSnapshot,
)

logger = logging.getLogger(__name__)

TIPAX_PROD_BASE = "https://omapi.tipax.ir"
TIPAX_SANDBOX_BASE = "https://omtestapi.tipax.ir"

_STATUS_MAP = {
    "registered": "created",
    "created": "created",
    "accepted": "picked_up",
    "pickedup": "picked_up",
    "picked_up": "picked_up",
    "intransit": "in_transit",
    "in_transit": "in_transit",
    "hub": "in_transit",
    "distribution": "out_for_delivery",
    "outfordelivery": "out_for_delivery",
    "out_for_delivery": "out_for_delivery",
    "delivered": "delivered",
    "returned": "returned_to_sender",
    "failed": "failed_attempt",
    "cancelled": "cancelled",
    "canceled": "cancelled",
}


def _map_status(raw: str | None) -> str:
    if not raw:
        return "in_transit"
    key = raw.strip().lower().replace(" ", "").replace("-", "_")
    if key in _STATUS_MAP:
        return _STATUS_MAP[key]
    if "تحویل" in raw and "عدم" not in raw:
        return "delivered"
    if "برگشت" in raw:
        return "returned_to_sender"
    if "لغو" in raw:
        return "cancelled"
    if "جمع" in raw or "پذیرش" in raw:
        return "picked_up"
    if "توزیع" in raw or "خروج" in raw:
        return "out_for_delivery"
    return "in_transit"


class TipaxCarrierAdapter(CarrierAdapter):
    """Official Tipax Order Management v3 integration."""

    code = "tipax"
    label_fa = "تیپاکس"

    def __init__(
        self,
        *,
        username: str = "",
        password: str = "",
        api_key: str = "",
        sandbox: bool = True,
        base_url: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.username = username.strip()
        self.password = password.strip()
        self.api_key = api_key.strip()
        self.sandbox = sandbox
        self.base_url = (base_url.strip() or (TIPAX_SANDBOX_BASE if sandbox else TIPAX_PROD_BASE)).rstrip("/")
        if get_settings().is_production and not self.base_url.startswith("https://"):
            raise ValueError("نشانی سرویس تیپاکس در محیط واقعی باید HTTPS باشد")
        self.transport = transport
        self._token: str | None = None
        self._token_expires: float = 0.0

    def is_configured(self) -> bool:
        return bool(self.username and self.password and self.api_key)

    async def health_check(self) -> dict[str, Any]:
        if not self.is_configured():
            return {
                "carrier": self.code,
                "label_fa": self.label_fa,
                "configured": False,
                "mode": "sandbox" if self.sandbox else "live",
                "base_url": self.base_url,
                "ok": False,
                "activation_required": (
                    "نیازمند قرارداد e-Tipax و تنظیم username، password و apiKey برای OM v3"
                ),
            }
        try:
            await self._get_token()
            return {
                "carrier": self.code,
                "label_fa": self.label_fa,
                "configured": True,
                "mode": "sandbox" if self.sandbox else "live",
                "base_url": self.base_url,
                "ok": True,
            }
        except CarrierError as exc:
            return {
                "carrier": self.code,
                "label_fa": self.label_fa,
                "configured": True,
                "mode": "sandbox" if self.sandbox else "live",
                "base_url": self.base_url,
                "ok": False,
                "message": str(exc),
            }

    async def _get_token(self) -> str:
        if not self.is_configured():
            raise CarrierError(
                "اعتبارنامهٔ تیپاکس (username، password، apiKey) تنظیم نشده است",
                code="tipax_unconfigured",
            )
        now = time.monotonic()
        if self._token and now < self._token_expires:
            return self._token
        try:
            async with httpx.AsyncClient(timeout=15, transport=self.transport) as client:
                resp = await client.post(
                    f"{self.base_url}/api/OM/v3/Account/token",
                    json={
                        "username": self.username,
                        "password": self.password,
                        "apiKey": self.api_key,
                    },
                )
        except httpx.HTTPError as exc:
            raise CarrierError("ارتباط با سرور احراز هویت تیپاکس برقرار نشد", retryable=True) from exc
        if resp.status_code >= 500 or resp.status_code == 429:
            raise CarrierError("سرویس احراز هویت تیپاکس موقتاً در دسترس نیست", retryable=True)
        if resp.is_error:
            raise CarrierError(f"احراز هویت تیپاکس ناموفق بود (کد {resp.status_code})", code="tipax_auth")
        data = resp.json() if resp.content else {}
        token = data.get("accessToken") or data.get("token") or (data.get("data") or {}).get("accessToken")
        if not token:
            raise CarrierError("توکن دسترسی از تیپاکس دریافت نشد", code="tipax_auth")
        self._token = str(token)
        self._token_expires = now + 1800
        return self._token

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        token = await self._get_token()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json", **kwargs.pop("headers", {})}
        try:
            async with httpx.AsyncClient(timeout=20, transport=self.transport) as client:
                resp = await client.request(method, f"{self.base_url}{path}", headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise CarrierError("خطای شبکه در ارتباط با تیپاکس", retryable=True) from exc
        if resp.status_code >= 500 or resp.status_code == 429:
            raise CarrierError("سرویس تیپاکس موقتاً پاسخگو نیست", retryable=True)
        if resp.is_error:
            raise CarrierError(
                f"تیپاکس درخواست را رد کرد (کد {resp.status_code})",
                retryable=False,
                code="tipax_rejected",
            )
        return resp.json() if resp.content else {}

    async def quote_shipment(
        self, origin: CarrierAddress, destination: CarrierAddress, parcel: CarrierParcel
    ) -> CarrierQuote:
        length, width, height = parcel.dimensions_mm or (200, 150, 100)
        body = {
            "packageInputs": [
                {
                    "origin": {"cityTitle": origin.city, "stateTitle": origin.province},
                    "destination": {"cityTitle": destination.city, "stateTitle": destination.province},
                    "weight": round(parcel.weight_g / 1000, 3),
                    "length": round(length / 10, 1),
                    "width": round(width / 10, 1),
                    "height": round(height / 10, 1),
                    "packageValue": parcel.value_irr,
                    "codValue": parcel.cod_amount_irr,
                }
            ]
        }
        data = await self._request("POST", "/api/OM/v3/Pricing", json=body)
        if isinstance(data, list) and data:
            entry = data[0]
        elif isinstance(data, dict):
            entry = data.get("data") if isinstance(data.get("data"), dict) else data
        else:
            entry = {}
        fee = int(entry.get("finalPrice") or entry.get("totalCost") or entry.get("price") or 0)
        if fee < 0:
            raise CarrierError("مبلغ استعلام تیپاکس نامعتبر است")
        return CarrierQuote(
            carrier_code=self.code,
            service_type=parcel.service_type or "express",
            fee_irr=fee,
            estimated_days_min=1,
            estimated_days_max=3,
            raw=entry if isinstance(entry, dict) else {},
        )

    async def create_shipment(
        self, origin: CarrierAddress, destination: CarrierAddress, parcel: CarrierParcel
    ) -> CarrierCreateResult:
        length, width, height = parcel.dimensions_mm or (200, 150, 100)
        payload = {
            "clientOrderId": parcel.idempotency_key,
            "packages": [
                {
                    "origin": {
                        "fullName": origin.name,
                        "mobile": origin.phone,
                        "stateTitle": origin.province,
                        "cityTitle": origin.city,
                        "fullAddress": origin.street,
                        "postalCode": origin.postal,
                        "plaque": origin.building_number,
                    },
                    "destination": {
                        "fullName": destination.name,
                        "mobile": destination.phone,
                        "stateTitle": destination.province,
                        "cityTitle": destination.city,
                        "fullAddress": destination.street,
                        "postalCode": destination.postal,
                        "plaque": destination.building_number,
                        "unit": destination.unit,
                        "description": destination.notes,
                    },
                    "weight": round(parcel.weight_g / 1000, 3),
                    "length": round(length / 10, 1),
                    "width": round(width / 10, 1),
                    "height": round(height / 10, 1),
                    "packageValue": parcel.value_irr,
                    "codValue": parcel.cod_amount_irr,
                    "paymentType": 30 if parcel.cod_amount_irr > 0 else 10,
                    "description": parcel.description,
                }
            ],
        }
        data = await self._request("POST", "/api/OM/v3/Orders", json=payload)
        entry = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data
        if isinstance(entry, list) and entry:
            entry = entry[0]
        if not isinstance(entry, dict):
            raise CarrierError("پاسخ ثبت سفارش تیپاکس نامعتبر است")
        ext_id = str(entry.get("orderId") or entry.get("id") or "").strip()
        tracking = str(entry.get("trackingCode") or entry.get("barcode") or ext_id).strip()
        if not ext_id or not tracking:
            raise CarrierError("تیپاکس کد رهگیری برنگرداند")
        fee = int(entry.get("finalPrice") or entry.get("price") or 0)
        return CarrierCreateResult(
            external_shipment_id=ext_id,
            tracking_number=tracking,
            status="created",
            quoted_fee_irr=max(0, fee),
            raw=entry,
        )

    async def cancel_shipment(self, external_id: str, tracking_number: str | None = None) -> bool:
        await self._request("DELETE", f"/api/OM/v3/Orders/{external_id}")
        return True

    async def track_shipment(
        self, tracking_number: str, external_id: str | None = None
    ) -> TrackingSnapshot:
        data = await self._request("GET", f"/api/OM/v3/Tracking/BriefTracking/{tracking_number}")
        entry = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data
        if not isinstance(entry, dict):
            return TrackingSnapshot(tracking_number=tracking_number, status="in_transit")
        status_raw = str(entry.get("status") or entry.get("parcelStatus") or "")
        events_raw = entry.get("events") or entry.get("history") or []
        events: list[TrackingEvent] = []
        if isinstance(events_raw, list):
            for ev in events_raw:
                if not isinstance(ev, dict):
                    continue
                events.append(
                    TrackingEvent(
                        at=str(ev.get("date") or ev.get("at") or datetime.now(UTC).isoformat()),
                        status=_map_status(str(ev.get("status") or ev.get("title") or "")),
                        location=str(ev.get("city") or ev.get("location") or ""),
                        description=str(ev.get("description") or ev.get("title") or ""),
                    )
                )
        return TrackingSnapshot(
            tracking_number=tracking_number,
            status=_map_status(status_raw),
            events=events,
            raw=entry,
        )
