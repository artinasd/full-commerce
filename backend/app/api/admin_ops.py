from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import require_permissions
from app.models import (
    AuditLog,
    Notification,
    Order,
    Plan,
    Post,
    Product,
    Review,
    SupportTicket,
    User,
)
from app.models.phase3 import NotificationTemplate
from app.schemas.schemas import (
    AdminCountsOut,
    AdminStatusOut,
    AuditLogOut,
    NotificationOut,
    RateStatusOut,
)
from app.services import audit, notifications, rates, sms

router = APIRouter(prefix="/admin", tags=["admin-ops"])


def notification_view(item: Notification, viewer: User) -> NotificationOut:
    out = NotificationOut.model_validate(item)
    if item.kind in notifications.AUTH_KINDS or "staff" not in viewer.permissions:
        out.payload = {}
    if "customers" not in viewer.permissions:
        out.email, out.telegram_id, out.user_id = None, None, None
    return out


@router.get("/notifications", response_model=list[NotificationOut])
async def list_notifications(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("settings")),
) -> list[NotificationOut]:
    stmt = select(Notification).order_by(Notification.created_at.desc()).limit(limit)
    if status_filter:
        stmt = stmt.where(Notification.status == status_filter)
    rows = (await session.execute(stmt)).scalars().all()
    return [notification_view(row, admin) for row in rows]


@router.post("/notifications/{notification_id}/retry", response_model=NotificationOut)
async def retry_notification(
    notification_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("settings")),
) -> NotificationOut:
    notification = await session.get(Notification, notification_id)
    if notification is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="اعلان پیدا نشد")
    if notification.kind in notifications.AUTH_KINDS or notification.status == "sent":
        raise HTTPException(status_code=409, detail="ارسال مجدد این اعلان مجاز نیست")
    notification.attempts = 0
    notification.next_retry_at = None
    notification.status = "pending"
    notification.sent_at = None
    audit.log(session, admin.id, "notification_retry", entity="notification", entity_id=notification.id)
    await session.commit()
    return notification_view(notification, admin)


class TemplateUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    channels: dict[str, bool] = Field(default_factory=dict)
    sms_template: str = Field(default="", max_length=600)
    email_subject: str = Field(default="", max_length=200)
    email_body: str = Field(default="", max_length=4000)


class TemplatePreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_kind: str = Field(max_length=48)
    sms_template: str = Field(default="", max_length=600)
    email_subject: str = Field(default="", max_length=200)
    email_body: str = Field(default="", max_length=4000)


@router.get("/notifications/templates", dependencies=[Depends(require_permissions("settings"))])
async def list_notification_templates(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    overrides = {
        row.event_kind: row for row in await session.scalars(select(NotificationTemplate))
    }
    items = []
    for kind, spec in notifications.EVENT_CATALOG.items():
        if not notifications.visible_event(kind):
            continue
        ov = overrides.get(kind)
        items.append(
            {
                "event_kind": kind,
                "label_fa": spec["label_fa"],
                "category": spec["category"],
                "marketing": spec["marketing"],
                "variables": [
                    {"name": v, "label_fa": notifications.VARIABLE_LABELS_FA.get(v, v)}
                    for v in spec["variables"]
                ],
                "enabled": ov.enabled if ov else True,
                "channels": dict(ov.channels) if ov else dict(spec["default_channels"]),
                "sms_template": ov.sms_template if (ov and ov.sms_template) else spec["default_sms"],
                "email_subject": ov.email_subject if (ov and ov.email_subject) else spec["default_email_subject"],
                "email_body": ov.email_body if (ov and ov.email_body) else spec["default_email_body"],
                "customized": ov is not None,
                "default_channels": spec["default_channels"],
                "default_sms": spec["default_sms"],
                "default_email_subject": spec["default_email_subject"],
                "default_email_body": spec["default_email_body"],
            }
        )
    return {"items": items}


@router.put("/notifications/templates/{event_kind}")
async def update_notification_template(
    event_kind: str,
    payload: TemplateUpdateIn,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("settings")),
) -> dict:
    spec = notifications.EVENT_CATALOG.get(event_kind)
    if not spec or not notifications.visible_event(event_kind):
        raise HTTPException(404, "رویداد اعلان یافت نشد")
    allowed = spec["variables"]
    for label, text in (
        ("قالب پیامک", payload.sms_template),
        ("موضوع ایمیل", payload.email_subject),
        ("متن ایمیل", payload.email_body),
    ):
        bad = notifications.validate_template_vars(text, allowed)
        if bad:
            raise HTTPException(
                422, f"متغیرهای غیرمجاز در {label}: {', '.join(bad)}"
            )
    valid_channels = {"email", "sms", "inbox", "telegram"}
    clean_channels = {k: bool(v) for k, v in payload.channels.items() if k in valid_channels}
    row = await session.get(NotificationTemplate, event_kind)
    now = datetime.now(UTC)
    if row:
        row.enabled = payload.enabled
        row.channels = clean_channels
        row.sms_template = payload.sms_template
        row.email_subject = payload.email_subject
        row.email_body = payload.email_body
        row.updated_by = admin.id
        row.updated_at = now
    else:
        session.add(
            NotificationTemplate(
                event_kind=event_kind,
                enabled=payload.enabled,
                channels=clean_channels,
                sms_template=payload.sms_template,
                email_subject=payload.email_subject,
                email_body=payload.email_body,
                updated_by=admin.id,
                updated_at=now,
            )
        )
    audit.log(session, admin.id, "notification_template_update", entity="notification_template", entity_id=event_kind)
    await session.commit()
    return {"ok": True, "event_kind": event_kind}


@router.delete("/notifications/templates/{event_kind}")
async def reset_notification_template(
    event_kind: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("settings")),
) -> dict:
    if not notifications.visible_event(event_kind):
        raise HTTPException(404, "رویداد اعلان یافت نشد")
    row = await session.get(NotificationTemplate, event_kind)
    if row:
        await session.delete(row)
        audit.log(
            session, admin.id, "notification_template_reset", entity="notification_template", entity_id=event_kind
        )
        await session.commit()
    return {"ok": True}


@router.post("/notifications/templates/preview", dependencies=[Depends(require_permissions("settings"))])
async def preview_notification_template(payload: TemplatePreviewIn) -> dict:
    spec = notifications.EVENT_CATALOG.get(payload.event_kind)
    if not spec or not notifications.visible_event(payload.event_kind):
        raise HTTPException(404, "رویداد اعلان یافت نشد")
    allowed = spec["variables"]
    sample = {
        "order_id": "a1b2c3d4",
        "customer_name": "سارا رضایی",
        "product_name": "پیراهن کتان",
        "plan_name": "آبی · M",
        "amount_irr": 2_450_000,
        "payment_method": "پرداخت در محل",
        "carrier": "پست پیشتاز",
        "tracking": "123456789012345678901234",
        "reason": "تأیید بررسی انبار",
        "alert_title": "پرداخت نیازمند بررسی",
        "alert_detail": "۱ تراکنش در صف تطبیق قرار دارد",
        "expires_at": "۱۴۰۵/۱۰/۲۰",
    }
    temp = NotificationTemplate(
        event_kind=payload.event_kind,
        enabled=True,
        channels=spec["default_channels"],
        sms_template=payload.sms_template or spec["default_sms"],
        email_subject=payload.email_subject or spec["default_email_subject"],
        email_body=payload.email_body or spec["default_email_body"],
    )
    bad = (
        notifications.validate_template_vars(temp.sms_template, allowed)
        + notifications.validate_template_vars(temp.email_subject, allowed)
        + notifications.validate_template_vars(temp.email_body, allowed)
    )
    if bad:
        raise HTTPException(422, f"متغیرهای غیرمجاز: {', '.join(sorted(set(bad)))}")
    sms_text = notifications.render_text(payload.event_kind, sample, temp)
    subject, body_text, html = notifications.render_email(payload.event_kind, sample, temp)
    return {"sms": sms_text, "email_subject": subject, "email_text": body_text, "email_html": html}


@router.get("/notifications/health", dependencies=[Depends(require_permissions("settings"))])
async def notifications_health(
    probe: bool = False,
    session: AsyncSession = Depends(get_session),
) -> dict:
    settings = get_settings()
    since = datetime.now(UTC) - timedelta(hours=24)
    sent_24h = int(
        await session.scalar(
            select(func.count(Notification.id)).where(
                Notification.status == "sent", Notification.created_at >= since
            )
        )
        or 0
    )
    failed_24h = int(
        await session.scalar(
            select(func.count(Notification.id)).where(
                Notification.status == "failed", Notification.created_at >= since
            )
        )
        or 0
    )
    pending_count = int(
        await session.scalar(
            select(func.count(Notification.id)).where(Notification.status == "pending")
        )
        or 0
    )
    sms_info = await sms.get_adapter().health_check() if probe else sms.provider_summary()
    return {
        "email": {
            "configured": settings.email_enabled,
            "tls": bool(settings.smtp_use_tls or settings.smtp_use_ssl),
            "host_set": bool(settings.smtp_host),
        },
        "sms": sms_info,
        "queue": {"pending": pending_count, "sent_24h": sent_24h, "failed_24h": failed_24h},
    }


@router.post("/notifications/retry-failed")
async def retry_all_failed(
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_permissions("settings")),
) -> dict:
    rows = list(
        await session.scalars(
            select(Notification).where(
                Notification.status == "failed",
                Notification.kind.notin_(notifications.AUTH_KINDS),
            ).limit(200)
        )
    )
    for row in rows:
        row.attempts = 0
        row.next_retry_at = None
        row.status = "pending"
        row.sent_at = None
    if rows:
        audit.log(session, admin.id, "notification_bulk_retry", entity="notification", meta={"count": len(rows)})
        await session.commit()
    return {"retried": len(rows)}


@router.get("/audit-logs", response_model=list[AuditLogOut], dependencies=[Depends(require_permissions("staff"))])
async def list_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
) -> list[AuditLogOut]:
    rows = (await session.execute(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit))).scalars().all()
    return [AuditLogOut.model_validate(row) for row in rows]


@router.get("/status", response_model=AdminStatusOut, dependencies=[Depends(require_permissions("settings"))])
async def admin_status(session: AsyncSession = Depends(get_session)) -> AdminStatusOut:
    settings = get_settings()
    info = await rates.get_rate()
    counts = AdminCountsOut(
        products=int(await session.scalar(select(func.count()).select_from(Product)) or 0),
        plans=int(await session.scalar(select(func.count()).select_from(Plan)) or 0),
        posts=int(await session.scalar(select(func.count()).select_from(Post)) or 0),
        reviews=int(await session.scalar(select(func.count()).select_from(Review)) or 0),
        users=int(await session.scalar(select(func.count()).select_from(User)) or 0),
        orders=int(await session.scalar(select(func.count()).select_from(Order)) or 0),
        open_tickets=int(
            await session.scalar(
                select(func.count()).select_from(SupportTicket).where(SupportTicket.status != "closed")
            )
            or 0
        ),
    )
    return AdminStatusOut(
        environment=settings.environment,
        email_enabled=settings.email_enabled,
        telegram_enabled=bool(settings.telegram_bot_token),
        mock_payments=settings.mock_payments,
        rate=RateStatusOut(
            usd_toman=info.usd_toman, source=info.source, stale=info.stale, updated_at=info.updated_at
        ),
        counts=counts,
    )
