"""Iran Post contractual B2B carrier adapter.

Iran Post does NOT expose a public open-access REST endpoint without a formal
merchant contract (*قرارداد سامانه‌های پستی*). Therefore this adapter NEVER fabricates
an undocumented URL or fakes live success: merchants must supply their contracted
base_url + credentials via environment variables or encrypted ProviderCredential.
"""

from __future__ import annotations

import logging
import re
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

IRAN_POST_BARCODE_RE = re.compile(r"^\d{16,24}$")

SERVICE_TYPES = {
    "pishtaz": "پست پیشتاز",
    "sefareshi": "پست سفارشی",
    "standard": "پست پیشتاز",
    "express": "پست ویژه",
}


class IranPostCarrierAdapter(CarrierAdapter):
    code = "iran_post"
    label_fa = "پست جمهوری اسلامی ایران"

    def __init__(
        self,
        *,
        base_url: str = "",
        api_key: str = "",
        username: str = "",
        password: str = "",
        contract_id: str = "",
        shop_id: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.base_url = base_url.strip().rstrip("/")
        self.api_key = api_key.strip()
        self.username = username.strip()
        self.password = password.strip()
        self.contract_id = contract_id.strip()
        self.shop_id = shop_id.strip()
        self.transport = transport

    def is_configured(self) -> bool:
        return bool(self.base_url and (self.api_key or (self.username and self.password)))

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
            headers["x-api-key"] = self.api_key
        return headers

    def _ensure_ready(self) -> None:
        if not self.is_configured():
            raise CarrierError(
                "اتصال مستقیم پست ایران نیازمند قرارداد رسمی (قرارداد سامانه‌های پستی) "
                "و تنظیم نشانی پایه، شناسه فروشگاه و کلید API است.",
                code="iran_post_unconfigured",
            )
        if get_settings().is_production and not self.base_url.startswith("https://"):
            raise CarrierError("نشانی سرویس پست ایران در محیط واقعی باید HTTPS باشد")

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        self._ensure_ready()
        auth = (self.username, self.password) if (self.username and self.password and not self.api_key) else None
        try:
            async with httpx.AsyncClient(timeout=20, transport=self.transport) as client:
                resp = await client.request(
                    method, f"{self.base_url}{path}", headers=self._headers(), auth=auth, **kwargs
                )
        except httpx.HTTPError as exc:
            raise CarrierError("خطای ارتباط با وب‌سرویس پست ایران", retryable=True) from exc
        if resp.status_code >= 500 or resp.status_code == 429:
            raise CarrierError("وب‌سرویس پست ایران موقتاً در دسترس نیست", retryable=True)
        if resp.is_error:
            raise CarrierError(
                f"پست ایران درخواست را رد کرد (کد {resp.status_code})",
                retryable=False,
                code="iran_post_rejected",
            )
        data = resp.json() if resp.content else {}
        return data if isinstance(data, dict) else {"data": data}

    async def health_check(self) -> dict[str, Any]:
        if not self.is_configured():
            return {
                "carrier": self.code,
                "label_fa": self.label_fa,
                "configured": False,
                "mode": "contract_required",
                "ok": False,
                "activation_required": (
                    "نیازمند قرارداد B2B شرکت ملی پست (ecomm.post.ir) یا تجمیع‌کنندهٔ مجاز (مانند تاپین/پستکس) "
                    "و تنظیم base_url، api_key و contract_id"
                ),
            }
        try:
            await self._request("GET", "/health")
            return {
                "carrier": self.code,
                "label_fa": self.label_fa,
                "configured": True,
                "mode": "live",
                "base_url": self.base_url,
                "contract_id": self.contract_id,
                "ok": True,
            }
        except CarrierError as exc:
            return {
                "carrier": self.code,
                "label_fa": self.label_fa,
                "configured": True,
                "mode": "live",
                "base_url": self.base_url,
                "ok": False,
                "message": str(exc),
            }

    async def quote_shipment(
        self, origin: CarrierAddress, destination: CarrierAddress, parcel: CarrierParcel
    ) -> CarrierQuote:
        payload = {
            "contract_id": self.contract_id,
            "shop_id": self.shop_id,
            "service_type": parcel.service_type or "pishtaz",
            "origin_postal_code": origin.postal,
            "destination_postal_code": destination.postal,
            "origin_city": origin.city,
            "destination_city": destination.city,
            "weight_g": parcel.weight_g,
            "value_irr": parcel.value_irr,
            "cod_amount_irr": parcel.cod_amount_irr,
        }
        data = await self._request("POST", "/parcels/quote", json=payload)
        entry = data.get("data") if isinstance(data.get("data"), dict) else data
        fee = int(entry.get("total_irr") or entry.get("fee_irr") or 0)
        return CarrierQuote(
            carrier_code=self.code,
            service_type=parcel.service_type or "pishtaz",
            fee_irr=max(0, fee),
            estimated_days_min=int(entry.get("min_days") or 2),
            estimated_days_max=int(entry.get("max_days") or 5),
            raw=entry,
        )

    async def create_shipment(
        self, origin: CarrierAddress, destination: CarrierAddress, parcel: CarrierParcel
    ) -> CarrierCreateResult:
        if parcel.tracking_hint and not IRAN_POST_BARCODE_RE.match(parcel.tracking_hint):
            raise CarrierError("بارکد پستی باید ۱۶ تا ۲۴ رقم عددی باشد")
        payload = {
            "idempotency_key": parcel.idempotency_key,
            "contract_id": self.contract_id,
            "shop_id": self.shop_id,
            "service_type": parcel.service_type or "pishtaz",
            "direction": parcel.direction,
            "weight_g": parcel.weight_g,
            "dimensions_mm": list(parcel.dimensions_mm) if parcel.dimensions_mm else None,
            "value_irr": parcel.value_irr,
            "cod_amount_irr": parcel.cod_amount_irr,
            "sender": {
                "name": origin.name,
                "phone": origin.phone,
                "province": origin.province,
                "city": origin.city,
                "address": origin.street,
                "postal_code": origin.postal,
            },
            "recipient": {
                "name": destination.name,
                "phone": destination.phone,
                "province": destination.province,
                "city": destination.city,
                "address": destination.street,
                "building_number": destination.building_number,
                "unit": destination.unit,
                "postal_code": destination.postal,
                "notes": destination.notes,
            },
        }
        data = await self._request("POST", "/parcels", json=payload)
        entry = data.get("data") if isinstance(data.get("data"), dict) else data
        ext_id = str(entry.get("id") or entry.get("parcel_id") or "").strip()
        tracking = str(entry.get("barcode") or entry.get("tracking_number") or "").strip()
        if not ext_id or not tracking:
            raise CarrierError("پست ایران شناسه یا بارکد رهگیری برنگرداند")
        return CarrierCreateResult(
            external_shipment_id=ext_id,
            tracking_number=tracking,
            status="created",
            quoted_fee_irr=max(0, int(entry.get("total_irr") or entry.get("fee_irr") or 0)),
            raw=entry,
        )

    async def cancel_shipment(self, external_id: str, tracking_number: str | None = None) -> bool:
        await self._request("POST", f"/parcels/{external_id}/cancel")
        return True

    async def track_shipment(
        self, tracking_number: str, external_id: str | None = None
    ) -> TrackingSnapshot:
        data = await self._request("GET", f"/parcels/track/{tracking_number}")
        entry = data.get("data") if isinstance(data.get("data"), dict) else data
        events = [
            TrackingEvent(
                at=str(ev.get("at") or datetime.now(UTC).isoformat()),
                status=str(ev.get("status") or "in_transit"),
                location=str(ev.get("location") or ""),
                description=str(ev.get("description") or ""),
            )
            for ev in (entry.get("events") or [])
            if isinstance(ev, dict)
        ]
        return TrackingSnapshot(
            tracking_number=tracking_number,
            status=str(entry.get("status") or "in_transit"),
            events=events,
            raw=entry,
        )
