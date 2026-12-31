"""Reusable SMS, Email, Telegram & Inbox notification automation engine.

Supports merchant-editable Persian templates with strict safe-variable whitelists,
XSS escaping for HTML emails, deduplication, per-channel retry recovery, customer
marketing opt-out enforcement, and sealed auth payloads scrubbed after delivery.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Any

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import VaultError, decrypt_json, encrypt_json
from app.core.jalali import format_jalali, format_toman_fa
from app.models import Notification, User
from app.models.phase3 import NotificationTemplate
from app.services import sms
from app.services.email import send_email

logger = logging.getLogger(__name__)

AUTH_KINDS = {"password_reset", "email_verify", "shipping_update", "staff_invite"}
MARKETING_KINDS = {"renewal_reminder", "abandoned_checkout_reminder", "customer_reengagement"}
INBOX_KINDS = {
    "order_placed",
    "order_paid",
    "payment_failed",
    "order_preparing",
    "shipment_dispatched",
    "shipment_delivered",
    "delivery_failed",
    "order_cancelled",
    "return_update",
    "refund_issued",
    "renewal_reminder",
    "renewal_confirmed",
    "support_reply",
    "back_in_stock",
    "abandoned_checkout_reminder",
}

EMAIL_KINDS = {
    "welcome_registered",
    "staff_invite",
    "shipping_update",
    "order_placed",
    "order_paid",
    "payment_failed",
    "order_preparing",
    "shipment_dispatched",
    "shipment_delivered",
    "delivery_failed",
    "order_cancelled",
    "return_update",
    "refund_issued",
    "renewal_reminder",
    "renewal_confirmed",
    "replacement_requested",
    "support_reply",
    "password_reset",
    "email_verify",
    "back_in_stock",
    "ops_alert",
    "abandoned_checkout_reminder",
    "customer_reengagement",
}

SMS_KINDS = {
    "welcome_registered",
    "shipping_update",
    "order_placed",
    "order_paid",
    "payment_failed",
    "order_preparing",
    "shipment_dispatched",
    "shipment_delivered",
    "delivery_failed",
    "order_cancelled",
    "return_update",
    "refund_issued",
    "renewal_reminder",
    "renewal_confirmed",
    "back_in_stock",
    "ops_alert",
    "abandoned_checkout_reminder",
    "customer_reengagement",
}

_VAR_RE = re.compile(r"\{\{\s*([a-z0-9_]+)\s*\}\}")

VARIABLE_LABELS_FA: dict[str, str] = {
    "store_name": "نام فروشگاه",
    "customer_name": "نام مشتری",
    "order_id": "شماره سفارش",
    "product_name": "نام محصول",
    "plan_name": "نام تنوع / پلن",
    "amount_toman": "مبلغ به تومان",
    "payment_method": "روش پرداخت",
    "carrier": "شرکت حمل",
    "tracking": "کد رهگیری",
    "url": "لینک مشاهده",
    "track_url": "لینک پیگیری مرسوله",
    "expires_at": "تاریخ انقضا",
    "jalali_date": "تاریخ شمسی",
    "reason": "علت / توضیحات",
    "alert_title": "عنوان هشدار",
    "alert_detail": "جزئیات هشدار",
}

# Event definitions for merchant template editor & defaults
EVENT_CATALOG: dict[str, dict[str, Any]] = {
    "welcome_registered": {
        "label_fa": "خوش‌آمدگویی ثبت‌نام",
        "category": "auth",
        "editable": True,
        "marketing": False,
        "variables": ["store_name", "customer_name", "jalali_date"],
        "default_channels": {"email": True, "sms": False, "inbox": False, "telegram": False},
        "default_sms": "سلام {{customer_name}}، به {{store_name}} خوش آمدید.",
        "default_email_subject": "خوش آمدید به {{store_name}}",
        "default_email_body": "سلام {{customer_name}}، حساب کاربری شما در {{store_name}} با موفقیت ایجاد شد.",
    },
    "order_placed": {
        "label_fa": "ثبت سفارش جدید / پرداخت در محل",
        "category": "order",
        "editable": True,
        "marketing": False,
        "variables": ["store_name", "order_id", "product_name", "amount_toman", "payment_method", "url", "jalali_date"],
        "default_channels": {"email": True, "sms": True, "inbox": True, "telegram": False},
        "default_sms": "{{store_name}}: سفارش {{order_id}} ثبت شد. مبلغ: {{amount_toman}} ({{payment_method}}).",
        "default_email_subject": "{{store_name}} · سفارش {{order_id}} ثبت شد",
        "default_email_body": "سفارش شما به شماره {{order_id}} در {{store_name}} ثبت شد.\nمبلغ: {{amount_toman}}\nروش پرداخت: {{payment_method}}\nمشاهده: {{url}}",
    },
    "order_paid": {
        "label_fa": "تأیید پرداخت",
        "category": "payment",
        "editable": True,
        "marketing": False,
        "variables": ["store_name", "order_id", "product_name", "plan_name", "amount_toman", "url", "jalali_date"],
        "default_channels": {"email": True, "sms": True, "inbox": True, "telegram": True},
        "default_sms": "{{store_name}}: پرداخت سفارش {{order_id}} تأیید شد. پیگیری: {{url}}",
        "default_email_subject": "{{store_name}} · پرداخت سفارش {{order_id}} تأیید شد",
        "default_email_body": "پرداخت سفارش {{order_id}} ({{product_name}}) تأیید شد و سفارش شما در حال پردازش است.\nمشاهده: {{url}}",
    },
    "payment_failed": {
        "label_fa": "پرداخت ناموفق",
        "category": "payment",
        "editable": True,
        "marketing": False,
        "variables": ["store_name", "order_id", "amount_toman", "url", "jalali_date"],
        "default_channels": {"email": True, "sms": False, "inbox": True, "telegram": False},
        "default_sms": "{{store_name}}: پرداخت سفارش {{order_id}} تکمیل نشد. پرداخت مجدد: {{url}}",
        "default_email_subject": "{{store_name}} · پرداخت سفارش {{order_id}} ناموفق بود",
        "default_email_body": "پرداخت سفارش {{order_id}} تأیید نشد. می‌توانید از طریق پیوند زیر دوباره تلاش کنید:\n{{url}}",
    },
    "order_preparing": {
        "label_fa": "شروع آماده‌سازی سفارش",
        "category": "fulfillment",
        "editable": True,
        "marketing": False,
        "variables": ["store_name", "order_id", "url", "jalali_date"],
        "default_channels": {"email": True, "sms": False, "inbox": True, "telegram": False},
        "default_sms": "{{store_name}}: سفارش {{order_id}} در حال آماده‌سازی است.",
        "default_email_subject": "{{store_name}} · سفارش {{order_id}} در حال آماده‌سازی",
        "default_email_body": "سفارش {{order_id}} وارد مرحله بسته‌بندی و آماده‌سازی شد.\nپیگیری: {{url}}",
    },
    "shipment_dispatched": {
        "label_fa": "ارسال مرسوله و کد رهگیری",
        "category": "shipping",
        "editable": True,
        "marketing": False,
        "variables": ["store_name", "order_id", "carrier", "tracking", "track_url", "url", "jalali_date"],
        "default_channels": {"email": True, "sms": True, "inbox": True, "telegram": False},
        "default_sms": "{{store_name}}: سفارش {{order_id}} با {{carrier}} ارسال شد. کد رهگیری: {{tracking}}",
        "default_email_subject": "{{store_name}} · مرسوله سفارش {{order_id}} ارسال شد",
        "default_email_body": "سفارش {{order_id}} تحویل {{carrier}} شد.\nکد رهگیری: {{tracking}}\nپیگیری: {{track_url}}",
    },
    "shipment_delivered": {
        "label_fa": "تحویل موفق سفارش",
        "category": "shipping",
        "editable": True,
        "marketing": False,
        "variables": ["store_name", "order_id", "url", "jalali_date"],
        "default_channels": {"email": True, "sms": True, "inbox": True, "telegram": False},
        "default_sms": "{{store_name}}: تحویل سفارش {{order_id}} ثبت شد. از خرید شما سپاسگزاریم.",
        "default_email_subject": "{{store_name}} · تحویل سفارش {{order_id}} ثبت شد",
        "default_email_body": "تحویل سفارش {{order_id}} تأیید شد. از خرید شما در {{store_name}} سپاسگزاریم.\n{{url}}",
    },
    "delivery_failed": {
        "label_fa": "عدم موفقیت در تحویل",
        "category": "shipping",
        "editable": True,
        "marketing": False,
        "variables": ["store_name", "order_id", "reason", "url", "jalali_date"],
        "default_channels": {"email": True, "sms": True, "inbox": True, "telegram": False},
        "default_sms": "{{store_name}}: تحویل سفارش {{order_id}} ناموفق بود ({{reason}}).",
        "default_email_subject": "{{store_name}} · عدم موفقیت در تحویل سفارش {{order_id}}",
        "default_email_body": "متأسفانه تحویل سفارش {{order_id}} انجام نشد.\nعلت: {{reason}}\nجزئیات: {{url}}",
    },
    "order_cancelled": {
        "label_fa": "لغو سفارش",
        "category": "order",
        "editable": True,
        "marketing": False,
        "variables": ["store_name", "order_id", "reason", "url", "jalali_date"],
        "default_channels": {"email": True, "sms": False, "inbox": True, "telegram": False},
        "default_sms": "{{store_name}}: سفارش {{order_id}} لغو شد. {{reason}}",
        "default_email_subject": "{{store_name}} · سفارش {{order_id}} لغو شد",
        "default_email_body": "سفارش {{order_id}} لغو شد.\nتوضیحات: {{reason}}\n{{url}}",
    },
    "return_update": {
        "label_fa": "به‌روزرسانی مرجوعی",
        "category": "returns",
        "editable": True,
        "marketing": False,
        "variables": ["store_name", "order_id", "reason", "url", "jalali_date"],
        "default_channels": {"email": True, "sms": True, "inbox": True, "telegram": False},
        "default_sms": "{{store_name}}: وضعیت مرجوعی سفارش {{order_id}} به‌روز شد: {{reason}}",
        "default_email_subject": "{{store_name}} · به‌روزرسانی مرجوعی سفارش {{order_id}}",
        "default_email_body": "وضعیت مرجوعی سفارش {{order_id}} تغییر کرد.\nجزئیات: {{reason}}\n{{url}}",
    },
    "refund_issued": {
        "label_fa": "ثبت بازپرداخت وجه",
        "category": "returns",
        "editable": True,
        "marketing": False,
        "variables": ["store_name", "order_id", "amount_toman", "reason", "url", "jalali_date"],
        "default_channels": {"email": True, "sms": True, "inbox": True, "telegram": False},
        "default_sms": "{{store_name}}: بازپرداخت {{amount_toman}} برای سفارش {{order_id}} ثبت شد.",
        "default_email_subject": "{{store_name}} · بازپرداخت سفارش {{order_id}} ثبت شد",
        "default_email_body": "مبلغ {{amount_toman}} برای سفارش {{order_id}} بازپرداخت شد.\nشرح: {{reason}}\n{{url}}",
    },
    "back_in_stock": {
        "label_fa": "اطلاع‌رسانی موجود شدن کالا",
        "category": "stock",
        "editable": True,
        "marketing": False,
        "variables": ["store_name", "product_name", "url", "jalali_date"],
        "default_channels": {"email": True, "sms": True, "inbox": True, "telegram": True},
        "default_sms": "{{store_name}}: «{{product_name}}» دوباره موجود شد! {{url}}",
        "default_email_subject": "{{store_name}} · {{product_name}} دوباره موجود شد",
        "default_email_body": "کالای «{{product_name}}» هم‌اکنون موجود و آماده سفارش است:\n{{url}}",
    },
    "ops_alert": {
        "label_fa": "هشدار عملیاتی مدیران",
        "category": "ops",
        "editable": True,
        "marketing": False,
        "variables": ["store_name", "alert_title", "alert_detail", "jalali_date"],
        "default_channels": {"email": True, "sms": False, "inbox": False, "telegram": True},
        "default_sms": "هشدار {{store_name}}: {{alert_title}} - {{alert_detail}}",
        "default_email_subject": "هشدار عملیاتی {{store_name}} · {{alert_title}}",
        "default_email_body": "{{alert_title}}\n{{alert_detail}}\nزمان: {{jalali_date}}",
    },
    "renewal_reminder": {
        "label_fa": "یادآوری تمدید اشتراک",
        "category": "marketing",
        "editable": True,
        "marketing": True,
        "variables": ["store_name", "product_name", "plan_name", "expires_at", "url", "jalali_date"],
        "default_channels": {"email": True, "sms": False, "inbox": True, "telegram": True},
        "default_sms": "{{store_name}}: اشتراک {{product_name}} تا {{expires_at}} معتبر است. تمدید: {{url}}",
        "default_email_subject": "{{store_name}} · یادآوری تمدید {{product_name}}",
        "default_email_body": "اشتراک {{product_name}} ({{plan_name}}) در تاریخ {{expires_at}} به پایان می‌رسد.\nتمدید: {{url}}",
    },
    "abandoned_checkout_reminder": {
        "label_fa": "یادآوری سبد خرید ناتمام",
        "category": "marketing",
        "editable": True,
        "marketing": True,
        "variables": ["store_name", "order_id", "amount_toman", "url", "jalali_date"],
        "default_channels": {"email": True, "sms": False, "inbox": True, "telegram": False},
        "default_sms": "{{store_name}}: برای بازبینی سبد خرید، پیوند را باز کنید: {{url}}",
        "default_email_subject": "یادآوری سبد خرید در {{store_name}}",
        "default_email_body": "برای بازبینی کالاهای سبد خرید، پیوند زیر را باز کنید.",
    },
    "customer_reengagement": {
        "label_fa": "دعوت به خرید دوباره",
        "category": "marketing",
        "editable": True,
        "marketing": True,
        "variables": ["store_name", "url", "jalali_date"],
        "default_channels": {"email": True, "sms": True, "inbox": False, "telegram": False},
        "default_sms": "به {{store_name}} سر بزنید و محصولات فروشگاه را ببینید: {{url}}",
        "default_email_subject": "دعوت به بازدید دوباره از {{store_name}}",
        "default_email_body": "برای دیدن محصولات فروشگاه، پیوند زیر را باز کنید.",
    },
}


def validate_template_vars(template: str, allowed_vars: list[str]) -> list[str]:
    """Return list of disallowed variable names found in template."""
    allowed = set(allowed_vars)
    found = set(_VAR_RE.findall(template or ""))
    return sorted(found - allowed)


def visible_event(kind: str) -> bool:
    store = get_settings().store
    return kind != "customer_reengagement" or (store.commerce.retention and store.currency != "USDT")


def render_safe_template(
    template: str,
    variables: dict[str, Any],
    allowed_vars: list[str] | set[str],
    *,
    html_escape: bool = False,
) -> str:
    """Substitute only whitelisted {{variable}} placeholders safely."""
    allowed = set(allowed_vars)

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in allowed:
            return ""
        raw = str(variables.get(key, ""))
        return escape(raw) if html_escape else raw

    return _VAR_RE.sub(_replace, template or "")


def enqueue(
    session: AsyncSession,
    kind: str,
    payload: dict[str, Any] | None = None,
    *,
    user_id: str | None = None,
    telegram_id: int | None = None,
    email: str | None = None,
    phone: str | None = None,
    dedupe_key: str | None = None,
) -> Notification:
    if dedupe_key:
        # Avoid duplicate pending/sent entries for the same idempotent event in the same session
        for obj in session.new:
            if isinstance(obj, Notification) and obj.dedupe_key == dedupe_key:
                return obj
    if kind in {"shipping_update", "staff_invite"} or (kind in AUTH_KINDS and get_settings().is_production):
        payload = {"sealed": encrypt_json(payload or {}, get_settings().vault_key_bytes)}
    notification = Notification(
        kind=kind,
        payload=payload or {},
        user_id=user_id,
        telegram_id=telegram_id,
        email=email,
        phone=phone,
        dedupe_key=dedupe_key,
        status="pending",
    )
    session.add(notification)
    return notification


async def enqueue_deduped(
    session: AsyncSession,
    kind: str,
    payload: dict[str, Any] | None = None,
    *,
    dedupe_key: str,
    user_id: str | None = None,
    telegram_id: int | None = None,
    email: str | None = None,
    phone: str | None = None,
) -> Notification:
    existing = await session.scalar(select(Notification).where(Notification.dedupe_key == dedupe_key))
    if existing:
        return existing
    return enqueue(
        session,
        kind,
        payload,
        user_id=user_id,
        telegram_id=telegram_id,
        email=email,
        phone=phone,
        dedupe_key=dedupe_key,
    )


def _order_url(payload: dict[str, Any]) -> str:
    settings = get_settings()
    if payload.get("url"):
        return str(payload["url"])
    order_id = payload.get("order_id")
    if order_id:
        return f"{settings.frontend_url.rstrip('/')}/orders/{order_id}"
    return f"{settings.frontend_url.rstrip('/')}/dashboard/orders"


def _build_variables(kind: str, payload: dict[str, Any]) -> dict[str, str]:
    settings = get_settings()
    store = settings.store
    raw_amount = payload.get("amount_irr")
    amount_toman = format_toman_fa(int(raw_amount)) if isinstance(raw_amount, int) else str(payload.get("amount_toman", ""))
    product_url = f"{settings.frontend_url.rstrip('/')}/products/{payload.get('slug', '')}" if kind == "back_in_stock" else _order_url(payload)
    return {
        "store_name": store.name,
        "customer_name": str(payload.get("customer_name") or "مشتری گرامی"),
        "order_id": str(payload.get("order_id") or "")[:12],
        "product_name": str(payload.get("product_name") or ""),
        "plan_name": str(payload.get("plan_name") or ""),
        "amount_toman": amount_toman,
        "payment_method": str(payload.get("payment_method") or ""),
        "carrier": str(payload.get("carrier") or ""),
        "tracking": str(payload.get("tracking") or ""),
        "url": product_url,
        "track_url": str(payload.get("track_url") or f"{settings.frontend_url.rstrip('/')}/track"),
        "expires_at": str(payload.get("expires_at") or ""),
        "jalali_date": format_jalali(datetime.now(UTC), store.timezone, include_time=True),
        "reason": str(payload.get("reason") or ""),
        "alert_title": str(payload.get("alert_title") or ""),
        "alert_detail": str(payload.get("alert_detail") or ""),
    }


def _store_message(kind: str, payload: dict) -> tuple[str, str, str]:
    settings = get_settings()
    store = settings.store
    subjects = {
        "order_paid": ("Your order is ready", "سفارش شما آماده است"),
        "order_placed": ("Order received", "سفارش شما ثبت شد"),
        "payment_failed": ("Payment failed", "پرداخت ناموفق بود"),
        "order_preparing": ("Preparing order", "سفارش در حال آماده‌سازی است"),
        "shipment_dispatched": ("Shipment dispatched", "مرسوله ارسال شد"),
        "shipment_delivered": ("Order delivered", "سفارش تحویل داده شد"),
        "delivery_failed": ("Delivery attempt failed", "عدم موفقیت در تحویل"),
        "order_cancelled": ("Order cancelled", "سفارش لغو شد"),
        "return_update": ("Return status updated", "وضعیت مرجوعی به‌روز شد"),
        "refund_issued": ("Refund recorded", "بازپرداخت ثبت شد"),
        "password_reset": ("Reset your password", "بازیابی رمز عبور"),
        "email_verify": ("Verify your email", "تأیید ایمیل"),
        "renewal_reminder": ("Your pass expires soon", "اشتراک شما به‌زودی تمام می‌شود"),
        "renewal_confirmed": ("Pass renewed", "اشتراک تمدید شد"),
        "back_in_stock": ("Back in stock", "دوباره موجود شد"),
        "welcome_registered": ("Welcome", "خوش آمدید"),
        "ops_alert": ("Operational alert", "هشدار عملیاتی"),
        "abandoned_checkout_reminder": ("Complete your checkout", "یادآوری تکمیل خرید"),
    }
    subject = subjects.get(kind, ("Account update", "اعلان حساب"))[0 if store.english else 1]
    url = payload.get("reset_url") or payload.get("verify_url") or _order_url(payload)
    if kind == "back_in_stock":
        url = settings.frontend_url.rstrip("/") + "/products/" + payload.get("slug", "")
    detail = " · ".join(
        str(payload[k]) for k in ("product_name", "plan_name", "tracking", "reason", "expires_at") if payload.get(k)
    )
    return subject, detail, url


def render_text(kind: str, payload: dict[str, Any], template_override: NotificationTemplate | None = None) -> str:
    if template_override and template_override.sms_template and kind in EVENT_CATALOG:
        return render_safe_template(
            template_override.sms_template,
            _build_variables(kind, payload),
            EVENT_CATALOG[kind]["variables"],
        )
    if not get_settings().store.classic:
        if kind in EVENT_CATALOG and EVENT_CATALOG[kind].get("default_sms") and not get_settings().store.english:
            return render_safe_template(
                EVENT_CATALOG[kind]["default_sms"],
                _build_variables(kind, payload),
                EVENT_CATALOG[kind]["variables"],
            )
        return "\n".join(filter(None, _store_message(kind, payload)))
    if kind == "back_in_stock":
        return f"موجودی {payload.get('product_name', '')} شارژ شد."
    if kind == "order_paid":
        return (
            "✅ پرداخت شما تأیید شد\n"
            f"سفارش: {payload.get('product_name', '')} — {payload.get('plan_name', '')}\n"
            "سفارش شما آماده است. جزئیات را در بخش سفارش‌های من ببینید.\n"
            f"{_order_url(payload)}"
        )
    if kind == "renewal_reminder":
        return (
            "⏳ اشتراک شما به‌زودی تمام می‌شود\n"
            f"{payload.get('product_name', '')} — {payload.get('plan_name', '')}\n"
            f"تاریخ انقضا: {payload.get('expires_at', '')}\n"
            f"برای تمدید سریع: {payload.get('renew_url') or _order_url(payload)}"
        )
    if kind == "renewal_confirmed":
        return (
            "✅ اشتراک شما تمدید شد\n"
            f"{payload.get('product_name', '')} — {payload.get('plan_name', '')}\n"
            f"تاریخ انقضای جدید: {payload.get('expires_at', '')}\n"
            f"مشاهده سفارش: {_order_url(payload)}"
        )
    if kind == "replacement_requested":
        return (
            "🔁 درخواست تعویض ثبت شد\n"
            f"سفارش: {payload.get('order_id', '')}\n"
            f"دلیل: {payload.get('reason', '')}"
        )
    if kind == "support_reply":
        return (
            "💬 پاسخ پشتیبانی هوش کارت\n"
            f"موضوع: {payload.get('subject', '')}\n"
            f"{payload.get('message', '')}"
        )
    if kind == "escalation":
        return f"🆘 ارجاع به ادمین\nکاربر: {payload.get('user', '')}\nپیام: {payload.get('message', '')}"
    if kind == "admin_new_order":
        return (
            "🧾 سفارش جدید\n"
            f"محصول: {payload.get('product_name', '')} — {payload.get('plan_name', '')}\n"
            f"مبلغ: {payload.get('amount_irr', 0):,} ریال"
        )
    if kind == "live_order_feed":
        kind_label = "تمدید اشتراک" if payload.get("is_renewal") else "خرید جدید"
        return (
            "⚡ سفارش جدید تحویل آنی شد!\n"
            f"محصول: {payload.get('product_name', '')} — {payload.get('plan_name', '')}\n"
            f"نوع: {kind_label}\n"
            "وضعیت: تحویل خودکار ✅"
        )
    if kind in EVENT_CATALOG:
        return render_safe_template(
            EVENT_CATALOG[kind]["default_sms"],
            _build_variables(kind, payload),
            EVENT_CATALOG[kind]["variables"],
        )
    return payload.get("text", "اعلان جدید")


def _email_layout(
    title: str,
    intro: str,
    rows: list[tuple[str, str]],
    cta_label: str | None,
    cta_url: str | None,
    footer: str,
) -> str:
    store = get_settings().store
    rows_html = "".join(
        f'<tr><td style="padding:10px 0;color:#44546b;font-size:13px;">{escape(label)}</td>'
        f'<td style="padding:10px 0;color:#0b1526;font-size:13px;font-weight:600;text-align:left;">{escape(value)}</td></tr>'
        for label, value in rows
    )
    cta_html = (
        f'<a href="{escape(cta_url, quote=True)}" style="display:inline-block;margin-top:20px;padding:12px 24px;'
        f'border-radius:12px;background:{escape(store.accent)};color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;">'
        f"{escape(cta_label)}</a>"
        if cta_label and cta_url
        else ""
    )
    subtitle = "فروشگاه اکانت هوش مصنوعی" if store.classic else store.headline
    return (
        f'<!doctype html><html lang="{store.locale}" dir="{store.direction}"><body style="margin:0;padding:24px;background:#f3f6fb;'
        "font-family:Tahoma,'Vazirmatn',Arial,sans-serif;\">"
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="max-width:560px;margin:0 auto;background:#ffffff;border-radius:20px;border:1px solid #e3e9f2;">'
        '<tr><td style="padding:24px 28px 8px;border-bottom:1px solid #eef2f8;">'
        f'<p style="margin:0;font-size:16px;font-weight:700;color:#0b1526;">{escape(store.name)}</p>'
        f'<p style="margin:4px 0 0;font-size:11px;color:#7b8aa1;">{escape(subtitle)}</p></td></tr>'
        f'<tr><td style="padding:24px 28px;"><h1 style="margin:0 0 8px;font-size:18px;color:#0b1526;">{escape(title)}</h1>'
        f'<p style="margin:0 0 16px;font-size:13px;line-height:1.9;color:#44546b;white-space:pre-line;">{escape(intro)}</p>'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{rows_html}</table>{cta_html}</td></tr>'
        '<tr><td style="padding:16px 28px 24px;border-top:1px solid #eef2f8;">'
        f'<p style="margin:0;font-size:11px;line-height:1.8;color:#7b8aa1;">{escape(footer)}</p></td></tr>'
        "</table></body></html>"
    )


def render_email(
    kind: str,
    payload: dict[str, Any],
    template_override: NotificationTemplate | None = None,
) -> tuple[str, str, str]:
    store = get_settings().store
    campaign = kind == "customer_reengagement" or (kind == "abandoned_checkout_reminder" and bool(payload.get("retention")))
    has_template = template_override and (template_override.email_subject or template_override.email_body)
    if (campaign or has_template) and kind in EVENT_CATALOG:
        vars_map = _build_variables(kind, payload)
        allowed = EVENT_CATALOG[kind]["variables"]
        subject = render_safe_template(
            (template_override and template_override.email_subject) or EVENT_CATALOG[kind]["default_email_subject"],
            vars_map,
            allowed,
        )
        body_text = render_safe_template(
            (template_override and template_override.email_body) or EVENT_CATALOG[kind]["default_email_body"],
            vars_map,
            allowed,
        )
        html = _email_layout(
            subject,
            body_text,
            [],
            "مشاهده فروشگاه" if campaign else None,
            vars_map["url"] if campaign else None,
            f"تنظیم پیام‌های بازاریابی در حساب کاربری {store.name}" if campaign else f"این ایمیل از طرف {store.name} ارسال شده است.",
        )
        if campaign:
            body_text = f"{body_text}\n{vars_map['url']}"
        return subject, body_text, html

    if kind == "staff_invite":
        title = f"دعوت به همکاری در {store.name}"
        detail = "برای فعال‌سازی حساب کاری خود تا ۲۴ ساعت آینده پیوند زیر را باز کنید."
        url = payload["url"]
        html = (
            f'<html dir="rtl"><h2>{escape(title)}</h2><p>{detail}</p>'
            f'<a href="{escape(url, quote=True)}">فعال‌سازی حساب</a></html>'
        )
        return title, f"{detail}\n{url}", html
    if kind == "shipping_update":
        labels = {
            "paid": ("Payment received", "پرداخت دریافت شد"),
            "shipped": ("Your shipment is on its way", "مرسوله ارسال شد"),
            "delivered": ("Delivery confirmed", "تحویل تأیید شد"),
            "return_requested": ("Return requested", "درخواست مرجوعی ثبت شد"),
            "return_approved": ("Return approved", "مرجوعی تأیید شد"),
            "return_declined": ("Return declined", "مرجوعی رد شد"),
            "returned": ("Return received", "کالای مرجوعی دریافت شد"),
            "replacement_shipped": ("Replacement shipped", "کالای جایگزین ارسال شد"),
            "replaced": ("Replacement delivered", "کالای جایگزین تحویل شد"),
            "refunded": ("Refund recorded", "بازپرداخت ثبت شد"),
            "pending": ("Complete your order", "تکمیل سفارش"),
        }
        title = labels.get(payload.get("event", ""), ("Order update", "به‌روزرسانی سفارش"))[0 if store.english else 1]
        url = payload["url"]
        detail = f"{title} · {payload['order_id']}"
        tracking_line = (
            f"\n{payload.get('carrier', '')} · {payload.get('tracking', '')}"
            if payload.get("tracking")
            else ""
        )
        return (
            f"{store.name} · {title}",
            f"{detail}{tracking_line}\n{url}\n{store.contact}",
            f'<html dir="{store.direction}"><h2>{escape(store.name)}</h2><p>{escape(detail)}</p>'
            + (
                f"<p>{escape(str(payload.get('carrier', '')))} · <bdi>{escape(str(payload.get('tracking', '')))}</bdi></p>"
                if payload.get("tracking")
                else ""
            )
            + f'<a href="{escape(url, quote=True)}">{escape(title)}</a><p>{escape(store.contact)}</p></html>',
        )
    if not store.classic:
        title, detail, url = _store_message(kind, payload)
        html = (
            f'<html lang="{store.locale}" dir="{store.direction}"><body style="font:16px/1.6 sans-serif">'
            f"<h2>{escape(store.name)}</h2><p>{escape(detail)}</p>"
            f'<a style="color:{store.accent}" href="{escape(url, quote=True)}">{escape(title)}</a>'
            f"<p>{escape(store.contact)}</p></body></html>"
        )
        return f"{store.name} · {title}", render_text(kind, payload), html

    product = str(payload.get("product_name", "") or "اکانت هوش مصنوعی")
    plan = str(payload.get("plan_name", "") or "")
    expires = str(payload.get("expires_at", "") or "")
    footer = "این ایمیل به‌صورت خودکار از طرف هوش کارت ارسال شده است."

    if kind == "renewal_reminder":
        renew_url = str(payload.get("renew_url") or _order_url(payload))
        subject = f"اشتراک {product} شما به‌زودی تمام می‌شود"
        text = (
            f"سلام!\n\nاشتراک {product} ({plan}) شما در تاریخ {expires} به پایان می‌رسد.\n"
            f"برای تمدید بدون قطعی سرویس از لینک زیر استفاده کنید:\n{renew_url}\n\nهوش کارت"
        )
        html = _email_layout(
            title="اشتراک شما به‌زودی تمام می‌شود",
            intro=f"اشتراک {product} ({plan}) شما به‌زودی به پایان می‌رسد. برای جلوگیری از قطع سرویس، همین حالا آن را تمدید کنید.",
            rows=[("محصول", product), ("پلن", plan), ("تاریخ انقضا", expires)],
            cta_label="تمدید اشتراک",
            cta_url=renew_url,
            footer=footer,
        )
        return subject, text, html
    if kind == "renewal_confirmed":
        order_url = _order_url(payload)
        subject = f"اشتراک {product} شما تمدید شد"
        text = (
            f"سلام!\n\nاشتراک {product} ({plan}) شما با موفقیت تمدید شد.\n"
            f"تاریخ انقضای جدید: {expires}\nمشاهده سفارش: {order_url}\n\nهوش کارت"
        )
        html = _email_layout(
            title="اشتراک شما با موفقیت تمدید شد",
            intro=f"پرداخت تمدید شما تأیید شد و اشتراک {product} ({plan}) تمدید شد.",
            rows=[("محصول", product), ("پلن", plan), ("تاریخ انقضای جدید", expires)],
            cta_label="مشاهده سفارش",
            cta_url=order_url,
            footer=footer,
        )
        return subject, text, html
    if kind == "order_paid":
        order_url = _order_url(payload)
        subject = f"پرداخت شما تأیید شد — {product}"
        text = (
            f"سلام!\n\nپرداخت سفارش {product} ({plan}) شما تأیید شد و سفارش آماده است.\n"
            f"مشاهده اکانت: {order_url}\n\nهوش کارت"
        )
        html = _email_layout(
            title="پرداخت شما تأیید شد",
            intro=f"اکانت {product} ({plan}) شما آماده است. جزئیات تحویل را در صفحه سفارش ببینید.",
            rows=[("محصول", product), ("پلن", plan)],
            cta_label="مشاهده سفارش",
            cta_url=order_url,
            footer=footer,
        )
        return subject, text, html
    if kind == "replacement_requested":
        order_url = _order_url(payload)
        subject = "درخواست تعویض شما ثبت شد"
        text = (
            f"سلام!\n\nدرخواست تعویض شما برای سفارش {payload.get('order_id', '')} ثبت شد.\n"
            f"دلیل: {payload.get('reason', '')}\nتیم پشتیبانی در اسرع وقت بررسی می‌کند.\n\nهوش کارت"
        )
        html = _email_layout(
            title="درخواست تعویض ثبت شد",
            intro="درخواست تعویض شما دریافت شد و تیم پشتیبانی در اسرع وقت آن را بررسی می‌کند.",
            rows=[("سفارش", str(payload.get("order_id", ""))), ("دلیل", str(payload.get("reason", "")))],
            cta_label="مشاهده سفارش",
            cta_url=order_url,
            footer=footer,
        )
        return subject, text, html
    if kind == "support_reply":
        subject = f"پاسخ پشتیبانی: {payload.get('subject', '')}"
        text = (
            f"سلام!\n\nتیم پشتیبانی هوش کارت به گفتگوی «{payload.get('subject', '')}» پاسخ داد:\n"
            f"{payload.get('message', '')}\n\nبرای مشاهده ادامه گفتگو وارد داشبورد شوید.\n\nهوش کارت"
        )
        html = _email_layout(
            title="پاسخ پشتیبانی هوش کارت",
            intro=f"تیم پشتیبانی به گفتگوی «{payload.get('subject', '')}» پاسخ داد:",
            rows=[("پیام", str(payload.get("message", "")))],
            cta_label="ورود به داشبورد",
            cta_url=f"{get_settings().frontend_url}/dashboard/support",
            footer=footer,
        )
        return subject, text, html
    if kind == "password_reset":
        reset_url = str(payload.get("reset_url", ""))
        subject = "بازیابی رمز عبور هوش کارت"
        text = (
            "سلام!\n\nبرای تنظیم رمز عبور جدید در هوش کارت روی لینک زیر کلیک کنید:\n"
            f"{reset_url}\n\nاگر این درخواست از طرف شما نبوده، این ایمیل را نادیده بگیرید.\n\nهوش کارت"
        )
        html = _email_layout(
            title="بازیابی رمز عبور",
            intro="درخواست تغییر رمز عبور برای حساب شما ثبت شد. برای تنظیم رمز جدید از دکمه زیر استفاده کنید.",
            rows=[("اعتبار لینک", f"{payload.get('ttl_minutes', 30)} دقیقه")],
            cta_label="تنظیم رمز عبور جدید",
            cta_url=reset_url,
            footer=footer,
        )
        return subject, text, html
    if kind == "email_verify":
        verify_url = str(payload.get("verify_url", ""))
        subject = "تأیید ایمیل حساب هوش کارت"
        text = (
            "سلام!\n\nبرای تأیید ایمیل خود در هوش کارت روی لینک زیر کلیک کنید:\n"
            f"{verify_url}\n\nهوش کارت"
        )
        html = _email_layout(
            title="تأیید ایمیل",
            intro="برای افزایش امنیت حساب کاربری و دریافت اعلان‌های مهم، ایمیل خود را تأیید کنید.",
            rows=[("اعتبار لینک", f"{payload.get('ttl_hours', 24)} ساعت")],
            cta_label="تأیید ایمیل",
            cta_url=verify_url,
            footer=footer,
        )
        return subject, text, html
    if kind == "back_in_stock":
        product_url = f"{get_settings().frontend_url.rstrip('/')}/products/{payload.get('slug', '')}"
        subject = f"{product} دوباره موجود شد!"
        text = f"سلام!\n\nاکانت {product} هم‌اکنون موجود و آماده تحویل آنی است:\n{product_url}\n\nهوش کارت"
        html = _email_layout(
            title="موجودی شارژ شد!",
            intro=f"اکانت {product} که منتظرش بودید دوباره موجود شده و آماده تحویل آنی است.",
            rows=[("محصول", product)],
            cta_label="مشاهده و خرید",
            cta_url=product_url,
            footer=footer,
        )
        return subject, text, html
    text = render_text(kind, payload)
    return "اعلان هوش کارت", text, _email_layout("اعلان هوش کارت", text, [], None, None, footer)


async def send_telegram_message(chat_id: int | str, text: str) -> bool:
    settings = get_settings()
    if not settings.telegram_bot_token:
        return False
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(url, json={"chat_id": chat_id, "text": text})
            return response.status_code == 200 and response.json().get("ok", False)
    except Exception:  # noqa: BLE001
        logger.warning("Telegram delivery failed")
        return False


MAX_RETRIES = 5


async def process_pending(session: AsyncSession, limit: int = 50) -> int:
    now = datetime.now(UTC)
    result = await session.execute(
        select(Notification)
        .where(
            Notification.status == "pending",
            or_(Notification.next_retry_at.is_(None), Notification.next_retry_at <= now),
        )
        .order_by(Notification.created_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    items = list(result.scalars().all())
    if not items:
        return 0

    sent = 0
    users = {
        u.id: u
        for u in await session.scalars(
            select(User).where(User.id.in_({n.user_id for n in items if n.user_id}))
        )
    }
    templates = {
        t.event_kind: t for t in await session.scalars(select(NotificationTemplate))
    }
    settings = get_settings()
    features = settings.store.features

    for notification in items:
        required = {
            "renewal_reminder": "renewals",
            "support_reply": "ai",
            "back_in_stock": "stockAlerts",
            "live_order_feed": "telegram",
        }.get(notification.kind)
        if required and (
            required not in features
            or (required == "renewals" and "account" not in settings.store.commerce.fulfillments)
        ):
            notification.status = "skipped"
            notification.next_retry_at = None
            continue

        template = templates.get(notification.kind)
        if template and not template.enabled and notification.kind not in AUTH_KINDS:
            notification.status = "skipped"
            notification.next_retry_at = None
            continue

        user = users.get(notification.user_id)
        channels = (
            template.channels
            if template and isinstance(template.channels, dict)
            else EVENT_CATALOG.get(notification.kind, {}).get("default_channels", {})
        )
        chat_id = (
            notification.telegram_id
            if notification.telegram_id is not None
            else (
                notification.payload.get("chat_id")
                if notification.kind == "live_order_feed"
                else (user.telegram_id if user else None)
            )
        )
        email = notification.email or (user.email if user else None)
        phone = notification.phone or (user.phone if user else None)
        payload = notification.payload
        auth_mail = notification.kind in AUTH_KINDS
        if auth_mail:
            chat_id = None
            if "sealed" in payload:
                try:
                    payload = decrypt_json(payload["sealed"], settings.vault_key_bytes)
                except VaultError:
                    notification.status = "failed"
                    notification.last_error = "invalid_encrypted_mail"
                    notification.payload = {}
                    notification.next_retry_at = None
                    logger.error("Undecryptable authentication notification %s", notification.id)
                    continue
        if notification.kind == "shipping_update":
            email = payload.get("recipient") or email
            phone = payload.get("phone") or phone

        # Enforce customer marketing opt-in/opt-out strictly
        allow_email = True if auth_mail else bool(channels.get("email", True))
        allow_sms = False if auth_mail else bool(channels.get("sms", False))
        allow_telegram = False if auth_mail else bool(channels.get("telegram", True))
        if notification.kind == "shipping_update" and phone and not email and settings.sms_enabled:
            # Mobile-only guest recovery link must be sent via SMS
            allow_sms = True
        if notification.kind in MARKETING_KINDS and user:
            if not user.marketing_email_opt_in:
                allow_email = False
            if not user.marketing_sms_opt_in:
                allow_sms = False
        campaign = notification.kind == "customer_reengagement" or (
            notification.kind == "abandoned_checkout_reminder" and bool(payload.get("retention"))
        )
        if campaign:
            from app.services.retention_jobs import delivery_channels

            consent_email, consent_sms = await delivery_channels(session, notification, user)
            allow_email = allow_email and consent_email
            allow_sms = allow_sms and consent_sms
            allow_telegram = False
            if not (allow_email or allow_sms):
                notification.status = "skipped"
                notification.next_retry_at = None
                continue
            email = user.email
            phone = user.phone

        delivered = set(payload.get("_delivered", []))
        error_reason = None
        if "telegram" not in features:
            chat_id = None

        if allow_telegram and chat_id is not None and "telegram" not in delivered:
            if await send_telegram_message(chat_id, render_text(notification.kind, payload, template)):
                delivered.add("telegram")
            else:
                error_reason = "telegram_delivery_failed"

        if allow_email and email and notification.kind in EMAIL_KINDS and "email" not in delivered:
            subject, body_text, html = render_email(notification.kind, payload, template)
            if await send_email(email, subject, body_text, html):
                delivered.add("email")
            else:
                error_reason = error_reason or "email_delivery_failed"

        if (
            allow_sms
            and phone
            and notification.kind in SMS_KINDS
            and "sms" not in delivered
            and (settings.sms_enabled or notification.kind == "shipping_update")
        ):
            sms_body = render_text(notification.kind, payload, template)
            if notification.kind == "shipping_update" and payload.get("url"):
                sms_body = f"{settings.store.name}: وضعیت سفارش {str(payload.get('order_id', ''))[:8]} به‌روز شد. {payload['url']}"
            if await sms.send_transactional_sms(phone, sms_body):
                delivered.add("sms")
            else:
                error_reason = error_reason or "sms_delivery_failed"

        if not campaign and notification.user_id and notification.kind in INBOX_KINDS:
            delivered.add("inbox")

        if delivered and not auth_mail:
            notification.payload = {**payload, "_delivered": sorted(delivered)}
        if delivered and not error_reason:
            notification.status = "sent"
            notification.sent_at = now
            notification.next_retry_at = None
            notification.last_error = None
            sent += 1
        else:
            if not delivered and error_reason is None:
                # No candidate contact channel exists; retrying will not succeed.
                notification.status = "skipped"
                notification.last_error = "no_delivery_channel"
                notification.next_retry_at = None
                continue
            notification.attempts = (notification.attempts or 0) + 1
            notification.last_error = (error_reason or "no_delivery_channel")[:400]
            if notification.attempts >= MAX_RETRIES:
                notification.status = "failed"
                notification.next_retry_at = None
            else:
                backoff_minutes = 2 ** notification.attempts
                notification.next_retry_at = now + timedelta(minutes=backoff_minutes)
        if auth_mail and notification.status != "pending":
            notification.payload = {}

    await session.commit()
    return sent
