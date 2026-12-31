from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.config import get_settings
from app.core.db import get_session_factory
from app.models import Payment
from app.services import checkout, digital, grocery, notifications, orders, payments, retention_jobs
from app.services.carriers import service as carrier_service
from app.services.publication import publish_due

logger = logging.getLogger(__name__)
WORKER_LOCK_KEY = "hoshcard:worker:lock"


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
            await session.scalars(
                select(Payment)
                .where(
                    Payment.gateway == "rial",
                    Payment.authority.in_(list(authorities.keys())),
                    Payment.status.in_(("pending", "expired", "failed")),
                    Payment.verified_at.is_(None),
                )
                .limit(limit)
            )
        )
        for payment in rows:
            if authorities.get(payment.authority or "") != payment.amount:
                continue
            try:
                verified = await payments.verify_zarinpal_detailed(
                    payment, payment.authority or "", "OK"
                )
            except payments.PaymentError:
                continue
            if verified:
                try:
                    await orders.mark_paid(
                        session, payment, reference=verified.ref_id, settlement_id=verified.ref_id
                    )
                    recovered += 1
                except orders.SettlementConflict:
                    await session.rollback()

    # 2. Check recent pending local payments with live authority that might have returned without callback
    pending_rows = list(
        await session.scalars(
            select(Payment)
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
    )
    for payment in pending_rows:
        if (payment.payload or {}).get("mock") or not payment.authority:
            continue
        if payment.authority in authorities:
            continue
        try:
            inquiry = await payments.inquiry_zarinpal(payment.authority)
            if inquiry and inquiry.status in {"PAID", "VERIFIED"}:
                verified = await payments.verify_zarinpal_detailed(payment, payment.authority, "OK")
                if verified:
                    await orders.mark_paid(
                        session, payment, reference=verified.ref_id, settlement_id=verified.ref_id
                    )
                    recovered += 1
        except (payments.PaymentError, orders.SettlementConflict):
            await session.rollback()
            continue
    return recovered


async def _work() -> None:
    failures = []
    for job in (
        recover_interrupted_zarinpal,
        orders.release_expired,
        grocery.expire_requests,
        digital.expire_uploads,
        orders.renew_reminders,
        orders.process_auto_renewals,
        carrier_service.sync_active_shipments,
        retention_jobs.expire_rewards,
        retention_jobs.queue_campaigns,
        notifications.process_pending,
        publish_due,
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
        await cache.compare_delete(WORKER_LOCK_KEY, owner)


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
