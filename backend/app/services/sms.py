"""Reusable Iranian SMS provider adapters (Kavenegar, Melipayamak, SMS.ir, dev mock)."""

from __future__ import annotations

import logging
import os
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_PHONE_RE = re.compile(r"^09\d{9}$")


def normalize_iran_phone(raw: str) -> str:
    """Normalize an Iranian mobile number to 09xxxxxxxxx format."""
    cleaned = (raw or "").translate(_PERSIAN_DIGITS).strip()
    cleaned = re.sub(r"[\s\-().]+", "", cleaned)
    if cleaned.startswith("+98"):
        cleaned = "0" + cleaned[3:]
    elif cleaned.startswith("0098"):
        cleaned = "0" + cleaned[4:]
    elif cleaned.startswith("98") and len(cleaned) == 12:
        cleaned = "0" + cleaned[2:]
    elif cleaned.startswith("9") and len(cleaned) == 10:
        cleaned = "0" + cleaned
    if not _PHONE_RE.match(cleaned):
        raise ValueError("شماره موبایل معتبر نیست (مثال: 09123456789)")
    return cleaned


class SmsProviderAdapter(ABC):
    name: str = "disabled"

    @abstractmethod
    async def send_otp(self, phone: str, code: str) -> bool: ...

    @abstractmethod
    async def send_text(self, phone: str, message: str) -> bool: ...

    async def health_check(self) -> dict[str, Any]:
        return {"provider": self.name, "configured": False, "mode": "disabled", "ok": False}


class DisabledSmsAdapter(SmsProviderAdapter):
    name = "disabled"

    async def send_otp(self, phone: str, code: str) -> bool:
        return False

    async def send_text(self, phone: str, message: str) -> bool:
        return False


class MockSmsAdapter(SmsProviderAdapter):
    """Non-production mock SMS adapter. NEVER logs OTP codes."""

    name = "mock"

    async def send_otp(self, phone: str, code: str) -> bool:
        settings = get_settings()
        return settings.sms_enabled and not settings.is_production

    async def send_text(self, phone: str, message: str) -> bool:
        settings = get_settings()
        if not settings.sms_enabled or settings.is_production:
            return False
        sink_dir = os.getenv("E2E_MAIL_DIR")
        if sink_dir and not settings.is_production:
            try:
                target = Path(sink_dir) / f"{phone}.sms"
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("a", encoding="utf-8") as handle:
                    handle.write(message.replace("\n", " ") + "\n")
            except OSError:
                logger.warning("Failed to write mock SMS sink file")
        return True

    async def health_check(self) -> dict[str, Any]:
        settings = get_settings()
        active = settings.sms_enabled and not settings.is_production
        return {
            "provider": self.name,
            "configured": active,
            "mode": "mock",
            "ok": active,
            "message": "حالت آزمایشی توسعه (پیامک واقعی ارسال نمی‌شود)" if active else "غیرفعال",
        }


class KavenegarSmsAdapter(SmsProviderAdapter):
    name = "kavenegar"

    def __init__(
        self,
        api_key: str,
        sender: str = "",
        template: str = "",
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.api_key = api_key.strip()
        self.sender = sender.strip()
        self.template = template.strip()
        self.transport = transport

    async def send_otp(self, phone: str, code: str) -> bool:
        if not self.api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=10, transport=self.transport) as client:
                if self.template:
                    url = f"https://api.kavenegar.com/v1/{self.api_key}/verify/lookup.json"
                    resp = await client.post(
                        url,
                        data={"receptor": phone, "token": code, "template": self.template},
                    )
                else:
                    store_name = get_settings().store.name
                    url = f"https://api.kavenegar.com/v1/{self.api_key}/sms/send.json"
                    resp = await client.post(
                        url,
                        data={
                            "receptor": phone,
                            "sender": self.sender,
                            "message": f"کد تایید {store_name}: {code}",
                        },
                    )
                if resp.status_code != 200:
                    return False
                try:
                    body = resp.json()
                    return isinstance(body, dict) and (body.get("return") or {}).get("status") == 200
                except ValueError:
                    return False
        except Exception:  # noqa: BLE001
            logger.warning("Kavenegar OTP SMS send failed")
            return False

    async def send_text(self, phone: str, message: str) -> bool:
        if not self.api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=10, transport=self.transport) as client:
                url = f"https://api.kavenegar.com/v1/{self.api_key}/sms/send.json"
                data = {"receptor": phone, "message": message}
                if self.sender:
                    data["sender"] = self.sender
                resp = await client.post(url, data=data)
                if resp.status_code != 200:
                    return False
                try:
                    body = resp.json()
                    return isinstance(body, dict) and (body.get("return") or {}).get("status") == 200
                except ValueError:
                    return False
        except Exception:  # noqa: BLE001
            logger.warning("Kavenegar transactional SMS send failed")
            return False

    async def health_check(self) -> dict[str, Any]:
        if not self.api_key:
            return {"provider": self.name, "configured": False, "mode": "live", "ok": False}
        try:
            async with httpx.AsyncClient(timeout=8, transport=self.transport) as client:
                url = f"https://api.kavenegar.com/v1/{self.api_key}/account/info.json"
                resp = await client.get(url)
                if resp.status_code != 200:
                    return {
                        "provider": self.name,
                        "configured": True,
                        "mode": "live",
                        "ok": False,
                        "message": f"کد پاسخ کاوه‌نگار: {resp.status_code}",
                    }
                entries = (resp.json().get("entries") or {}) if isinstance(resp.json(), dict) else {}
                return {
                    "provider": self.name,
                    "configured": True,
                    "mode": "live",
                    "ok": True,
                    "credit": entries.get("remaincredit"),
                    "expire_date": entries.get("expiredate"),
                }
        except Exception:  # noqa: BLE001
            logger.warning("Kavenegar health check failed")
            return {
                "provider": self.name,
                "configured": True,
                "mode": "live",
                "ok": False,
                "message": "خطا در ارتباط با کاوه‌نگار",
            }


class MelipayamakSmsAdapter(SmsProviderAdapter):
    name = "melipayamak"

    def __init__(
        self,
        api_key: str,
        sender: str = "",
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.api_key = api_key.strip()
        self.sender = sender.strip()
        self.transport = transport

    async def send_otp(self, phone: str, code: str) -> bool:
        if not self.api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=10, transport=self.transport) as client:
                resp = await client.post(
                    f"https://console.melipayamak.com/api/send/otp/{self.api_key}",
                    json={"to": phone, "args": [code]},
                )
                if resp.status_code != 200:
                    return False
                try:
                    body = resp.json()
                    return isinstance(body, dict) and bool(body.get("code") or body.get("recId") or body.get("status") in {"success", "ok", 1, "1"})
                except ValueError:
                    return False
        except Exception:  # noqa: BLE001
            logger.warning("Melipayamak OTP SMS send failed")
            return False

    async def send_text(self, phone: str, message: str) -> bool:
        if not self.api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=10, transport=self.transport) as client:
                payload: dict[str, Any] = {"to": phone, "text": message}
                if self.sender:
                    payload["from"] = self.sender
                resp = await client.post(
                    f"https://console.melipayamak.com/api/send/simple/{self.api_key}",
                    json=payload,
                )
                if resp.status_code != 200:
                    return False
                try:
                    body = resp.json()
                    return isinstance(body, dict) and bool(body.get("recId") or body.get("status") in {"success", "ok", 1, "1"})
                except ValueError:
                    return False
        except Exception:  # noqa: BLE001
            logger.warning("Melipayamak transactional SMS send failed")
            return False

    async def health_check(self) -> dict[str, Any]:
        if not self.api_key:
            return {"provider": self.name, "configured": False, "mode": "live", "ok": False}
        try:
            async with httpx.AsyncClient(timeout=8, transport=self.transport) as client:
                resp = await client.get(
                    f"https://console.melipayamak.com/api/receive/credit/{self.api_key}"
                )
                ok = resp.status_code == 200
                credit = resp.json().get("amount") if ok and isinstance(resp.json(), dict) else None
                return {
                    "provider": self.name,
                    "configured": True,
                    "mode": "live",
                    "ok": ok,
                    "credit": credit,
                }
        except Exception:  # noqa: BLE001
            logger.warning("Melipayamak health check failed")
            return {
                "provider": self.name,
                "configured": True,
                "mode": "live",
                "ok": False,
                "message": "خطا در ارتباط با ملی‌پیامک",
            }


class SmsIrAdapter(SmsProviderAdapter):
    """Official SMS.ir REST API v1 adapter (api.sms.ir/v1)."""

    name = "smsir"

    def __init__(
        self,
        api_key: str,
        sender: str = "",
        template_id: str = "",
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.api_key = api_key.strip()
        self.sender = sender.strip()
        self.template_id = template_id.strip()
        self.transport = transport

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def send_otp(self, phone: str, code: str) -> bool:
        if not self.api_key or not self.template_id:
            return False
        try:
            template_int = int(self.template_id)
        except ValueError:
            logger.warning("SMS.ir templateId must be an integer")
            return False
        try:
            async with httpx.AsyncClient(timeout=10, transport=self.transport) as client:
                resp = await client.post(
                    "https://api.sms.ir/v1/send/verify",
                    headers=self._headers(),
                    json={
                        "mobile": phone,
                        "templateId": template_int,
                        "parameters": [{"name": "Code", "value": code}],
                    },
                )
                return resp.status_code == 200 and resp.json().get("status") == 1
        except Exception:  # noqa: BLE001
            logger.warning("SMS.ir OTP send failed")
            return False

    async def send_text(self, phone: str, message: str) -> bool:
        if not self.api_key or not self.sender:
            return False
        try:
            line_number = int(self.sender)
        except ValueError:
            logger.warning("SMS.ir lineNumber must be numeric")
            return False
        try:
            async with httpx.AsyncClient(timeout=10, transport=self.transport) as client:
                resp = await client.post(
                    "https://api.sms.ir/v1/send/bulk",
                    headers=self._headers(),
                    json={
                        "lineNumber": line_number,
                        "messageText": message,
                        "mobiles": [phone],
                        "sendDateTime": None,
                    },
                )
                return resp.status_code == 200 and resp.json().get("status") == 1
        except Exception:  # noqa: BLE001
            logger.warning("SMS.ir bulk SMS send failed")
            return False

    async def health_check(self) -> dict[str, Any]:
        if not self.api_key:
            return {"provider": self.name, "configured": False, "mode": "live", "ok": False}
        try:
            async with httpx.AsyncClient(timeout=8, transport=self.transport) as client:
                resp = await client.get("https://api.sms.ir/v1/credit", headers=self._headers())
                ok = resp.status_code == 200 and resp.json().get("status") == 1
                credit = resp.json().get("data") if ok else None
                return {
                    "provider": self.name,
                    "configured": True,
                    "mode": "live",
                    "ok": ok,
                    "credit": credit,
                }
        except Exception:  # noqa: BLE001
            logger.warning("SMS.ir health check failed")
            return {
                "provider": self.name,
                "configured": True,
                "mode": "live",
                "ok": False,
                "message": "خطا در ارتباط با SMS.ir",
            }


_adapter_override: SmsProviderAdapter | None = None


def set_adapter_override(adapter: SmsProviderAdapter | None) -> None:
    """Install a deterministic fixture adapter during tests."""
    global _adapter_override
    _adapter_override = adapter


def get_adapter() -> SmsProviderAdapter:
    if _adapter_override is not None:
        return _adapter_override
    settings = get_settings()
    if "sms" not in settings.store.features:
        return DisabledSmsAdapter()
    provider = settings.sms_provider.strip().lower()
    if provider == "kavenegar" and settings.sms_api_key:
        return KavenegarSmsAdapter(settings.sms_api_key, settings.sms_sender, settings.sms_template)
    if provider == "melipayamak" and settings.sms_api_key:
        return MelipayamakSmsAdapter(settings.sms_api_key, settings.sms_sender)
    if provider in {"smsir", "sms.ir"} and settings.sms_api_key:
        return SmsIrAdapter(settings.sms_api_key, settings.sms_sender, settings.sms_template)
    if provider == "mock" and not settings.is_production:
        return MockSmsAdapter()
    return DisabledSmsAdapter()


async def send_otp_sms(phone: str, code: str) -> bool:
    """Send a login/verification OTP via configured SMS provider. Never logs the code."""
    return await get_adapter().send_otp(phone, code)


async def send_transactional_sms(phone: str, message: str) -> bool:
    """Send a transactional/notification SMS via configured SMS provider."""
    try:
        normalized = normalize_iran_phone(phone)
    except ValueError:
        return False
    return await get_adapter().send_text(normalized, message)


def provider_summary() -> dict[str, Any]:
    settings = get_settings()
    adapter = get_adapter()
    provider = settings.sms_provider.strip().lower()
    return {
        "provider": adapter.name if _adapter_override else provider,
        "enabled": settings.sms_enabled or (_adapter_override is not None),
        "mode": "mock" if adapter.name == "mock" else ("live" if settings.sms_enabled else "disabled"),
        "feature_active": "sms" in settings.store.features,
        "has_sender": bool(settings.sms_sender.strip()),
        "has_template": bool(settings.sms_template.strip()),
    }
