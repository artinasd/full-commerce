"""Optional authoritative Iranian postal code verification adapter (GNAF / Iran Post).

Format validation alone NEVER grants authoritative verification status.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.url_safety import validate_external_base_url
from app.models.phase3 import ProviderCredential
from app.services import locations, vault
from app.services.normalization import normalize

logger = logging.getLogger(__name__)

VerificationStatus = Literal["unverified", "format_only", "verified", "mismatch", "unavailable"]


@dataclass(frozen=True)
class PostalVerificationResult:
    postal: str
    format_valid: bool
    status: VerificationStatus
    authoritative: bool
    message: str
    suggested: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "postal": self.postal,
            "format_valid": self.format_valid,
            "verification_status": self.status,
            "authoritative": self.authoritative,
            "message": self.message,
            "suggested": self.suggested,
        }


class PostalVerificationAdapter(ABC):
    name: str = "disabled"

    @abstractmethod
    async def verify(
        self,
        postal: str,
        *,
        expected_province: str | None = None,
        expected_city: str | None = None,
    ) -> PostalVerificationResult: ...


class DisabledPostalAdapter(PostalVerificationAdapter):
    name = "disabled"

    async def verify(
        self,
        postal: str,
        *,
        expected_province: str | None = None,
        expected_city: str | None = None,
    ) -> PostalVerificationResult:
        return PostalVerificationResult(
            postal=postal,
            format_valid=True,
            status="format_only",
            authoritative=False,
            message="ساختار کد پستی معتبر است اما استعلام رسمی پست (GNAF) پیکربندی نشده است.",
        )


class FixturePostalAdapter(PostalVerificationAdapter):
    """Deterministic fixture adapter strictly for automated tests and non-production demos."""

    name = "fixture"

    def __init__(self, records: dict[str, dict[str, Any]]):
        self.records = records

    async def verify(
        self,
        postal: str,
        *,
        expected_province: str | None = None,
        expected_city: str | None = None,
    ) -> PostalVerificationResult:
        record = self.records.get(postal)
        if not record:
            return PostalVerificationResult(
                postal=postal,
                format_valid=True,
                status="mismatch",
                authoritative=True,
                message="کد پستی در پایگاه استعلام آزمایشی یافت نشد.",
            )
        if expected_province and record.get("province"):
            if normalize(record["province"]) != normalize(expected_province):
                return PostalVerificationResult(
                    postal=postal,
                    format_valid=True,
                    status="mismatch",
                    authoritative=True,
                    message="کد پستی با استان انتخاب‌شده مطابقت ندارد.",
                    suggested=record,
                )
        if expected_city and record.get("city"):
            if normalize(record["city"]) != normalize(expected_city):
                return PostalVerificationResult(
                    postal=postal,
                    format_valid=True,
                    status="mismatch",
                    authoritative=True,
                    message="کد پستی با شهر انتخاب‌شده مطابقت ندارد.",
                    suggested=record,
                )
        return PostalVerificationResult(
            postal=postal,
            format_valid=True,
            status="verified",
            authoritative=True,
            message="کد پستی توسط استعلام آزمایشی تأیید شد.",
            suggested=record,
        )


class IranPostGnafAdapter(PostalVerificationAdapter):
    """Contractual GNAF postal verification client. Requires merchant-supplied base URL & API key."""

    name = "gnaf"

    def __init__(self, base_url: str, api_key: str, *, transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key.strip()
        self.transport = transport

    async def verify(
        self,
        postal: str,
        *,
        expected_province: str | None = None,
        expected_city: str | None = None,
    ) -> PostalVerificationResult:
        if not self.base_url or not self.api_key:
            return PostalVerificationResult(
                postal=postal,
                format_valid=True,
                status="unavailable",
                authoritative=False,
                message="اعتبارنامهٔ سرویس GNAF تنظیم نشده است.",
            )
        if get_settings().is_production and not self.base_url.startswith("https://"):
            return PostalVerificationResult(
                postal=postal,
                format_valid=True,
                status="unavailable",
                authoritative=False,
                message="نشانی سرویس GNAF در محیط واقعی باید HTTPS باشد.",
            )
        try:
            async with httpx.AsyncClient(timeout=10, transport=self.transport) as client:
                response = await client.post(
                    self.base_url,
                    headers={"Authorization": f"Bearer {self.api_key}", "x-api-key": self.api_key},
                    json={"postal_code": postal},
                )
            if response.status_code == 404:
                return PostalVerificationResult(
                    postal=postal,
                    format_valid=True,
                    status="mismatch",
                    authoritative=True,
                    message="کد پستی در سامانهٔ رسمی پست یافت نشد.",
                )
            if response.is_error:
                return PostalVerificationResult(
                    postal=postal,
                    format_valid=True,
                    status="unavailable",
                    authoritative=False,
                    message="سرویس استعلام کد پستی موقتاً در دسترس نیست.",
                )
            body = response.json()
        except Exception:  # noqa: BLE001
            logger.warning("GNAF postal verification request failed")
            return PostalVerificationResult(
                postal=postal,
                format_valid=True,
                status="unavailable",
                authoritative=False,
                message="ارتباط با سرویس استعلام کد پستی برقرار نشد.",
            )
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, dict):
            data = body if isinstance(body, dict) else {}
        if not data or body.get("found") is False:
            return PostalVerificationResult(
                postal=postal,
                format_valid=True,
                status="mismatch",
                authoritative=True,
                message="کد پستی در سامانهٔ رسمی پست یافت نشد.",
            )
        suggested = {
            "province": str(data.get("province") or data.get("state") or "").strip(),
            "city": str(data.get("city") or data.get("town") or "").strip(),
            "street": str(data.get("street") or data.get("address") or "").strip(),
            "building_number": str(data.get("building_number") or data.get("house_number") or "").strip(),
        }
        if expected_province and suggested["province"]:
            exp_prov = locations.get_province(expected_province)
            exp_name = exp_prov["name_fa"] if exp_prov else expected_province
            if normalize(suggested["province"]) != normalize(exp_name):
                return PostalVerificationResult(
                    postal=postal,
                    format_valid=True,
                    status="mismatch",
                    authoritative=True,
                    message="کد پستی با استان انتخاب‌شده مطابقت ندارد.",
                    suggested=suggested,
                )
        if expected_city and suggested["city"]:
            if normalize(suggested["city"]) != normalize(expected_city):
                return PostalVerificationResult(
                    postal=postal,
                    format_valid=True,
                    status="mismatch",
                    authoritative=True,
                    message="کد پستی با شهر انتخاب‌شده مطابقت ندارد.",
                    suggested=suggested,
                )
        return PostalVerificationResult(
            postal=postal,
            format_valid=True,
            status="verified",
            authoritative=True,
            message="کد پستی توسط سامانهٔ رسمی پست تأیید شد.",
            suggested=suggested,
        )


_active_override: PostalVerificationAdapter | None = None


def set_adapter_override(adapter: PostalVerificationAdapter | None) -> None:
    """Test hook to install a deterministic fixture adapter."""
    global _active_override
    _active_override = adapter


async def resolve_adapter(session: AsyncSession | None = None) -> PostalVerificationAdapter:
    if _active_override is not None:
        return _active_override
    settings = get_settings()
    base_url = settings.gnaf_api_url.strip()
    api_key = settings.gnaf_api_key.strip()
    if session is not None:
        row = await session.get(ProviderCredential, "gnaf")
        if row and row.encrypted_secrets:
            try:
                secrets = vault.decrypt_item(row.encrypted_secrets)
                db_base = str(secrets.get("base_url") or "").strip()
                if db_base:
                    # Never pair a DB-overridden base_url with env-var credentials.
                    base_url = validate_external_base_url(db_base, require_https=settings.is_production)
                    api_key = str(secrets.get("api_key") or "").strip()
                else:
                    api_key = str(secrets.get("api_key") or api_key).strip()
            except Exception:  # noqa: BLE001
                logger.warning("Failed to decrypt or validate stored GNAF credentials")
                return DisabledPostalAdapter()
    if base_url and api_key:
        return IranPostGnafAdapter(base_url, api_key)
    return DisabledPostalAdapter()


async def is_configured(session: AsyncSession | None = None) -> bool:
    adapter = await resolve_adapter(session)
    return not isinstance(adapter, DisabledPostalAdapter)
