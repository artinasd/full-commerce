"""Reusable Iranian carrier adapter contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

CarrierCode = Literal["manual", "tipax", "iran_post"]

NORMALIZED_STATUSES = (
    "pending",
    "created",
    "picked_up",
    "in_transit",
    "out_for_delivery",
    "delivered",
    "failed_attempt",
    "returned_to_sender",
    "cancelled",
    "submission_failed",
)

CARRIER_LABELS_FA: dict[str, str] = {
    "manual": "ارسال دستی / پیک فروشگاهی",
    "tipax": "تیپاکس",
    "iran_post": "پست جمهوری اسلامی ایران",
    "pickup": "تحویل حضوری",
}

STATUS_LABELS_FA: dict[str, str] = {
    "pending": "در صف ثبت مرسوله",
    "created": "ثبت‌شده نزد حامل",
    "picked_up": "تحویل گرفته‌شده توسط حامل",
    "in_transit": "در حال ارسال بین‌شهری",
    "out_for_delivery": "در مسیر تحویل به گیرنده",
    "delivered": "تحویل داده شده",
    "failed_attempt": "تلاش ناموفق تحویل",
    "returned_to_sender": "برگشت به فرستنده",
    "cancelled": "لغو شده",
    "submission_failed": "خطا در ثبت نزد حامل",
}


class CarrierError(Exception):
    def __init__(self, message: str, *, retryable: bool = False, code: str = "carrier_error"):
        super().__init__(message)
        self.retryable = retryable
        self.code = code


@dataclass(frozen=True)
class CarrierAddress:
    name: str
    phone: str
    province: str
    city: str
    street: str
    postal: str
    building_number: str = ""
    unit: str = ""
    notes: str = ""


@dataclass(frozen=True)
class CarrierParcel:
    weight_g: int = 500
    dimensions_mm: tuple[int, int, int] | None = None
    value_irr: int = 0
    cod_amount_irr: int = 0
    service_type: str = "standard"
    description: str = "کالای فروشگاهی"
    idempotency_key: str = ""
    tracking_hint: str | None = None
    direction: Literal["outbound", "return"] = "outbound"


@dataclass(frozen=True)
class CarrierQuote:
    carrier_code: str
    service_type: str
    fee_irr: int
    estimated_days_min: int = 1
    estimated_days_max: int = 4
    currency: str = "IRR"
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CarrierCreateResult:
    external_shipment_id: str
    tracking_number: str
    status: str = "created"
    quoted_fee_irr: int = 0
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TrackingEvent:
    at: str
    status: str
    location: str = ""
    description: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "at": self.at,
            "status": self.status,
            "location": self.location,
            "description": self.description,
        }


@dataclass(frozen=True)
class TrackingSnapshot:
    tracking_number: str
    status: str
    events: list[TrackingEvent] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)


class CarrierAdapter(ABC):
    code: CarrierCode
    label_fa: str

    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    async def health_check(self) -> dict[str, Any]: ...

    @abstractmethod
    async def quote_shipment(
        self, origin: CarrierAddress, destination: CarrierAddress, parcel: CarrierParcel
    ) -> CarrierQuote: ...

    @abstractmethod
    async def create_shipment(
        self, origin: CarrierAddress, destination: CarrierAddress, parcel: CarrierParcel
    ) -> CarrierCreateResult: ...

    @abstractmethod
    async def cancel_shipment(self, external_id: str, tracking_number: str | None = None) -> bool: ...

    @abstractmethod
    async def track_shipment(
        self, tracking_number: str, external_id: str | None = None
    ) -> TrackingSnapshot: ...

    async def create_return_shipment(
        self, origin: CarrierAddress, destination: CarrierAddress, parcel: CarrierParcel
    ) -> CarrierCreateResult:
        # By default swap origin and destination for a return parcel.
        return_parcel = CarrierParcel(
            weight_g=parcel.weight_g,
            dimensions_mm=parcel.dimensions_mm,
            value_irr=parcel.value_irr,
            cod_amount_irr=0,
            service_type=parcel.service_type,
            description=f"مرجوعی: {parcel.description}",
            idempotency_key=parcel.idempotency_key,
            tracking_hint=parcel.tracking_hint,
            direction="return",
        )
        return await self.create_shipment(destination, origin, return_parcel)
