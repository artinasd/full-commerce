from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def _send_sync(to: str, subject: str, text: str, html: str | None) -> bool:
    settings = get_settings()
    if not settings.email_enabled:
        return False
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = f"{settings.store.name if not settings.store.classic else settings.smtp_from_name} <{settings.smtp_from}>"
    message["To"] = to
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")
    try:
        tls_context = ssl.create_default_context()
        if settings.smtp_use_ssl:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=15, context=tls_context) as server:
                if settings.smtp_username:
                    server.login(settings.smtp_username, settings.smtp_password)
                server.send_message(message)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as server:
                if settings.smtp_use_tls:
                    server.starttls(context=tls_context)
                if settings.smtp_username:
                    server.login(settings.smtp_username, settings.smtp_password)
                server.send_message(message)
        return True
    except Exception:  # noqa: BLE001
        logger.warning("SMTP delivery failed")
        return False


async def send_email(to: str, subject: str, text: str, html: str | None = None) -> bool:
    if not to or not get_settings().email_enabled:
        return False
    return await asyncio.to_thread(_send_sync, to, subject, text, html)
