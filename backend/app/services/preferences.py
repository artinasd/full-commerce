"""Runtime preferences for the one deployed store. Secrets stay in Settings/ProviderCredential."""

from typing import Annotated, Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session
from app.core.money import MAX_IRR
from app.models.merchant import MerchantConfig
from app.services.shipping import Rules

Account = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9۰-۹][a-zA-Z0-9۰-۹./_-]*$")]


class Accounts(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, str_min_length=1, str_max_length=32, strict=True
    )
    clearing: Account = "1101"
    sales: Account = "4101"
    freight: Account = "4102"
    tax: Account = "2101"
    discounts: Account = "4201"
    returns: Account = "4202"


class AuthPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    login_mode: Literal["combined", "mobile_only", "email_only"] = "combined"
    otp_resend_cooldown_seconds: int = Field(default=60, ge=15, le=300)
    otp_ttl_seconds: int = Field(default=180, ge=60, le=600)
    otp_max_attempts: int = Field(default=5, ge=3, le=10)
    mobile_guest_checkout: bool = True


class AddressPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    require_postal_code: bool = True
    allow_po_box_postal: bool = False
    require_building_number: bool = False
    require_national_id: bool = False
    enable_delivery_instructions: bool = True
    authoritative_postal_check: Literal["off", "advisory", "required"] = "off"


class CodPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    enabled: bool = False
    min_order_irr: int = Field(default=0, ge=0, le=MAX_IRR)
    max_order_irr: int = Field(default=50_000_000, ge=0, le=MAX_IRR)
    fee_irr: int = Field(default=0, ge=0, le=MAX_IRR)
    fee_bps: int = Field(default=0, ge=0, le=2000)
    eligible_provinces: list[str] = Field(default_factory=list, max_length=31)
    eligible_cities: list[str] = Field(default_factory=list, max_length=200)
    eligible_shipping_methods: list[str] = Field(default_factory=list, max_length=50)
    allow_guests: bool = False
    require_verified_phone: bool = True
    max_open_cod_orders: int = Field(default=2, ge=1, le=20)
    block_after_failed_deliveries: int = Field(default=2, ge=0, le=20)

    @model_validator(mode="after")
    def check_bounds(self):
        if self.min_order_irr > self.max_order_irr:
            raise ValueError("حداقل مبلغ پرداخت در محل نباید از حداکثر بیشتر باشد")
        return self


class OriginAddress(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=80)
    warehouse_id: str = Field(default="main", min_length=1, max_length=36)
    sender_name: str = Field(min_length=1, max_length=100)
    phone: str = Field(min_length=6, max_length=24)
    province: str = Field(min_length=1, max_length=80)
    city: str = Field(min_length=1, max_length=80)
    street: str = Field(min_length=2, max_length=180)
    building_number: str = Field(default="", max_length=24)
    postal: str = Field(min_length=5, max_length=20)
    is_default: bool = False


class CarrierPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    enabled_carriers: list[Literal["manual", "tipax", "iran_post"]] = Field(
        default_factory=lambda: ["manual"], min_length=1
    )
    default_carrier: Literal["manual", "tipax", "iran_post"] = "manual"
    auto_sync_tracking: bool = True
    origins: list[OriginAddress] = Field(default_factory=list, max_length=20)


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    revision: int = Field(default=0, ge=0)
    name: str = Field(min_length=1, max_length=80)
    contact: EmailStr
    logo: str = Field(pattern=r"^/[a-zA-Z0-9_-][a-zA-Z0-9_/-]*\.(svg|png|webp)$", max_length=240)
    accent: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    legal_name: str = Field(default="", max_length=150)
    address: str = Field(default="", max_length=320)
    phone: str = Field(default="", max_length=32, pattern=r"^[\d+() -]*$")
    tax_id: str = Field(default="", max_length=32)
    social: list[
        Annotated[
            str,
            StringConstraints(pattern=r"^https://[a-zA-Z0-9.-]+(/[a-zA-Z0-9._/?=&%#-]*)?$", max_length=256),
        ]
    ] = Field(default_factory=list, max_length=6)
    invoice_footer: str = Field(default="", max_length=500)
    multi_warehouse: bool = False
    low_stock: int = Field(default=3, ge=0, le=1000000)
    stock_alerts: bool = True
    delivery_alerts: bool = True
    analytics: bool = True
    accounting: bool = True
    imports: bool = True
    accounts: Accounts = Field(default_factory=Accounts)
    shipping: Rules | None = None
    auth: AuthPreferences = Field(default_factory=AuthPreferences)
    address_rules: AddressPreferences = Field(default_factory=AddressPreferences)
    cod: CodPreferences = Field(default_factory=CodPreferences)
    carriers: CarrierPreferences = Field(default_factory=CarrierPreferences)

    def public(self):
        return self.model_dump(include={"name", "contact", "phone", "logo", "accent", "social"})


async def preferences(db: AsyncSession) -> Preferences:
    store = get_settings().store
    row = await db.get(MerchantConfig, store.id)
    if row:
        return Preferences.model_validate({**row.settings, "revision": row.revision})
    return Preferences(name=store.name, contact=store.contact, logo=store.logo, accent=store.accent)


def enabled_module(module: str):
    async def check(db: AsyncSession = Depends(get_session)):
        if not getattr(await preferences(db), module):
            raise HTTPException(404, "این بخش غیرفعال است")

    return check
