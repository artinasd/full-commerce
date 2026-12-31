from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.config import get_settings
from app.core.db import get_session_factory
from app.models import AuthToken, Notification, Payment
from app.models.models import CheckoutRequest
from app.services import checkout, digital, grocery, notifications, orders, payments, retention_jobs
from app.services.carriers import service as carrier_service
from app.services.publication import publish_due

logger = logging.getLogger(__name__)
WORKER_LOCK_KEY = "hoshcard:worker:lock"


async def purge_expired_records(session: AsyncSession) -> int:
    """Enforce retention policies on short-lived auth tokens, notifications, and checkout records."""
    settings = get_settings()
    now = datetime.now(UTC)
    removed = 0
    auth_cutoff = now - timedelta(days=settings.auth_token_retention_days)
    res = await session.execute(
        delete(AuthToken).where(
            (AuthToken.expires_at < auth_cutoff)
            | ((AuthToken.used_at.is_not(None)) & (AuthToken.used_at < auth_cutoff))
            | ((AuthToken.revoked_at.is_not(None)) & (AuthToken.revoked_at < auth_cutoff))
        )
    )
    removed += res.rowcount or 0
    notif_cutoff = now - timedelta(days=settings.notification_retention_days)
    res = await session.execute(
        delete(Notification).where(
            Notification.status.in_(("sent", "failed", "skipped")),
            Notification.created_at < notif_cutoff,
        )
    )
    removed += res.rowcount or 0
    req_cutoff = now - timedelta(days=settings.checkout_request_retention_days)
    res = await session.execute(
        delete(CheckoutRequest).where(
            CheckoutRequest.created_at.is_not(None),
            CheckoutRequest.created_at < req_cutoff,
        )
    )
    removed += res.rowcount or 0
    await session.commit()
    return removed


async def recover_interrupted_zarinpal(session: AsyncSession, limit: int = 50) -> int:
    """Recover paid-but-unverified Zarinpal transactions after missing browser returns."""
    settings = get_settings()
    if not settings.zarinpal_merchant_id or not checkout.rial_enabled():
        return 0
    recovered = 0
    cutoff = datetime.now(UTC) - timedelta(hours=24)

    # 1. Fetch Zarinpal's authoritative unVerified list (last 100)
    authorities: dict[str, int] = {}
    try:
        for entry in await payments.fetch_unverified_zarinpal():
            auth = str(entry.get("authority") or "").strip()
            amt = entry.get("amount")
            if auth and isinstance(amt, int):
                authorities[auth] = amt
    except payments.PaymentError:
        logger.warning("Zarinpal unVerified recovery poll temporarily unavailable")

    if authorities:
        rows = list(
            (
                await session.execute(
                    select(Payment.id, Payment.authority, Payment.amount)
                    .where(
                        Payment.gateway == "rial",
                        Payment.authority.in_(list(authorities.keys())),
                        Payment.status.in_(("pending", "expired", "failed")),
                        Payment.verified_at.is_(None),
                    )
                    .limit(limit)
                )
            ).all()
        )
        for payment_id, authority, amount in rows:
            if authorities.get(authority or "") != amount:
                continue
            payment = await session.get(Payment, payment_id)
            if not payment or payment.verified_at is not None:
                continue
            try:
                verified = await payments.verify_zarinpal_detailed(payment, authority or "", "OK")
            except payments.PaymentError:
                await session.rollback()
                continue
            if verified:
                try:
                    await orders.mark_paid(
                        session, payment, reference=verified.ref_id, settlement_id=verified.ref_id
                    )
                    recovered += 1
                except orders.SettlementConflict:
                    await session.rollback()
            else:
                await session.commit()

    # 2. Check recent pending local payments with live authority that might have returned without callback
    pending_rows = list(
        (
            await session.execute(
                select(Payment.id, Payment.authority, Payment.payload)
                .where(
                    Payment.gateway == "rial",
                    Payment.status == "pending",
                    Payment.authority.is_not(None),
                    Payment.created_at >= cutoff,
                    Payment.created_at <= datetime.now(UTC) - timedelta(minutes=2),
                )
                .order_by(Payment.created_at)
                .limit(20)
            )
        ).all()
    )
    for payment_id, authority, payload in pending_rows:
        if (payload or {}).get("mock") or not authority or authority in authorities:
            continue
        payment = await session.get(Payment, payment_id)
        if not payment or payment.status != "pending" or payment.verified_at is not None:
            continue
        try:
            inquiry = await payments.inquiry_zarinpal(authority)
            if inquiry and inquiry.status in {"PAID", "VERIFIED"}:
                verified = await payments.verify_zarinpal_detailed(payment, authority, "OK")
                if verified:
                    await orders.mark_paid(
                        session, payment, reference=verified.ref_id, settlement_id=verified.ref_id
                    )
                    recovered += 1
                else:
                    await session.commit()
        except (payments.PaymentError, orders.SettlementConflict):
            await session.rollback()
            continue
    return recovered


async def _work() -> None:
    failures = []
    for job in (
        orders.release_expired,
        grocery.expire_requests,
        digital.expire_uploads,
        publish_due,
        recover_interrupted_zarinpal,
        orders.renew_reminders,
        orders.process_auto_renewals,
        carrier_service.sync_active_shipments,
        retention_jobs.expire_rewards,
        retention_jobs.queue_campaigns,
        notifications.process_pending,
        purge_expired_records,
    ):
        # A failed transaction must not starve expiry or outbound delivery on subsequent ticks.
        try:
            async with get_session_factory()() as session:
                count = await job(session)
                if count:
                    logger.info("job=%s processed=%s", job.__name__, count)
        except Exception as exc:
            failures.append(exc)
    if failures:
        raise ExceptionGroup("Background jobs failed", failures)


async def run_once() -> bool:
    owner = secrets.token_hex(16)
    if not await cache.acquire_lock(WORKER_LOCK_KEY, owner):
        return False
    task = asyncio.create_task(_work())
    try:
        while not task.done():
            done, _ = await asyncio.wait({task}, timeout=15)
            if not done and not await cache.renew_lock(WORKER_LOCK_KEY, owner):
                raise RuntimeError("Worker lease lost")
        await task
        return True
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        try:
            await cache.compare_delete(WORKER_LOCK_KEY, owner)
        except Exception:  # noqa: BLE001
            logger.warning("Failed to release worker lock")


async def worker_loop(stop_event: asyncio.Event, interval_seconds: int = 30) -> None:
    while not stop_event.is_set():
        try:
            await run_once()
        except Exception:  # noqa: BLE001
            logger.exception("Background worker iteration failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except TimeoutError:
            continue
