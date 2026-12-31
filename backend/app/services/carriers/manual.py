"""Complete manual carrier workflow (local fleet, store courier, or manually booked post)."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from typing import Any

from app.services.carriers.base import (
    CarrierAdapter,
    CarrierAddress,
    CarrierCreateResult,
    CarrierParcel,
    CarrierQuote,
    TrackingEvent,
    TrackingSnapshot,
)


class ManualCarrierAdapter(CarrierAdapter):
    code = "manual"
    label_fa = "ارسال دستی / پیک فروشگاهی"

    def is_configured(self) -> bool:
        return True

    async def health_check(self) -> dict[str, Any]:
        return {
            "carrier": self.code,
            "label_fa": self.label_fa,
            "configured": True,
            "mode": "manual",
            "ok": True,
            "message": "همیشه فعال (ثبت دستی بارنامه و به‌روزرسانی توسط همکاران)",
        }

    async def quote_shipment(
        self, origin: CarrierAddress, destination: CarrierAddress, parcel: CarrierParcel
    ) -> CarrierQuote:
        base = 500_000 if origin.province == destination.province else 800_000
        extra_kg = max(0, (parcel.weight_g - 1000 + 999) // 1000)
        return CarrierQuote(
            carrier_code=self.code,
            service_type=parcel.service_type or "manual",
            fee_irr=base + extra_kg * 150_000,
            estimated_days_min=1 if origin.province == destination.province else 2,
            estimated_days_max=2 if origin.province == destination.province else 5,
        )

    async def create_shipment(
        self, origin: CarrierAddress, destination: CarrierAddress, parcel: CarrierParcel
    ) -> CarrierCreateResult:
        stamp = datetime.now(UTC).strftime("%Y%m%d")
        prefix = "RTN" if parcel.direction == "return" else "MNL"
        tracking = (parcel.tracking_hint or "").strip() or f"{prefix}-{stamp}-{secrets.token_hex(3).upper()}"
        ext_id = f"manual-{secrets.token_hex(6)}"
        return CarrierCreateResult(
            external_shipment_id=ext_id,
            tracking_number=tracking,
            status="created",
            quoted_fee_irr=0,
            raw={"direction": parcel.direction, "service_type": parcel.service_type},
        )

    async def cancel_shipment(self, external_id: str, tracking_number: str | None = None) -> bool:
        return True

    async def track_shipment(
        self, tracking_number: str, external_id: str | None = None
    ) -> TrackingSnapshot:
        return TrackingSnapshot(
            tracking_number=tracking_number,
            status="created",
            events=[
                TrackingEvent(
                    at=datetime.now(UTC).isoformat(),
                    status="created",
                    description="مرسوله به‌صورت دستی ثبت شده است.",
                )
            ],
        )
