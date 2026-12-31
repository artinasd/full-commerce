from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta

import pyotp
from sqlalchemy import and_, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import InventoryItem, Plan, StockMovement
from app.services import license_stock
from app.services.industry import today
from app.services.vault import encrypt_item


async def add_items(
    session: AsyncSession,
    plan_id: str,
    payloads: Iterable[dict],
    *,
    warehouse_id: str = "main",
    unit_cost_irr: int | None = None,
    log: bool = True,
    actor_id: str | None = None,
    batch_code: str | None = None,
    expires_on: date | None = None,
    track_serials: bool = False,
) -> int:
    """Bound database parameters and memory without committing partial imports."""
    plan = await session.get(Plan, plan_id, with_for_update=True)
    if not plan or plan.fulfillment == "download":
        raise ValueError("This variant cannot receive inventory")
    if plan.fulfillment == "license":
        await license_stock.lock_for_import(session, plan.id)
        await license_stock.index_legacy(session, plan.id)
    tracked = bool(batch_code or expires_on or track_serials)
    if tracked and plan.fulfillment != "physical":
        raise ValueError("Tracked stock requires physical fulfillment")
    # Physical units carry no credentials. Keep allocation IDs but avoid 50k redundant encryptions.
    empty = encrypt_item({}) if plan.fulfillment == "physical" else None
    count = 0
    chunk = []
    fingerprints = []
    for payload in payloads:
        serial_number = payload.get("serial_number") if track_serials else None
        if plan.fulfillment == "physical":
            payload = {}
        elif plan.fulfillment == "license":
            gift = payload.get("gift_code")
            key = payload.get("license_key") if gift is None else gift
            if not isinstance(key, str) or not key.strip() or len(key) > 1024:
                raise ValueError("A license key is required")
            if gift is not None and ("digital" not in get_settings().store.commerce.industries
                                     or payload.get("license_key") is not None):
                raise ValueError("Gift code delivery is disabled or the row has two codes")
            payload = {"license_key": key.strip()}
            if gift is not None:
                payload["kind"] = "gift_code"
            fingerprints.append(license_stock.digest(key.strip()))
        else:
            if not all(isinstance(payload.get(k), str) and payload[k].strip() for k in ("email", "password")):
                raise ValueError("Each inventory item needs at least email and password")
            if secret := payload.get("totp_secret"):
                try:
                    pyotp.TOTP(secret).now()
                except Exception:
                    raise ValueError("کلید رمز یک‌بارمصرف نامعتبر است") from None
        chunk.append(
            {
                "plan_id": plan_id,
                "encrypted_payload": empty or encrypt_item(payload),
                "warehouse_id": warehouse_id,
                "unit_cost_irr": unit_cost_irr,
                "status": "available",
                **({"batch_code": batch_code, "expires_on": expires_on, "serial_number": serial_number} if tracked else {}),
            }
        )
        if len(chunk) == 500:
            await license_stock.record_batch(session, plan.id, fingerprints)
            fingerprints.clear()
            await session.execute(insert(InventoryItem), chunk)
            chunk.clear()
        count += 1
    if chunk:
        await license_stock.record_batch(session, plan.id, fingerprints)
        await session.execute(insert(InventoryItem), chunk)
    if log and count:
        session.add(
            StockMovement(
                plan_id=plan_id,
                warehouse_id=warehouse_id,
                kind="add",
                quantity=count,
                delta=count,
                actor_id=actor_id,
            )
        )
    return count


def sellable_stock():
    return and_(
        InventoryItem.status == "available",
        or_(InventoryItem.expires_on.is_(None), InventoryItem.expires_on >= today()),
    )


async def available_count(session: AsyncSession, plan_id: str) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(InventoryItem)
            .where(InventoryItem.plan_id == plan_id, sellable_stock())
        )
        or 0
    )


async def available_counts(session: AsyncSession, plan_ids: list[str]) -> dict[str, int]:
    if not plan_ids:
        return {}
    rows = await session.execute(
        select(InventoryItem.plan_id, func.count())
        .where(InventoryItem.plan_id.in_(plan_ids), sellable_stock())
        .group_by(InventoryItem.plan_id)
    )
    return {plan_id: int(count) for plan_id, count in rows.all()}


async def reserve_item(
    session: AsyncSession, plan_id: str, order_id: str, ttl_seconds: int
) -> InventoryItem | None:
    """Atomically claim one available item for an order using row-level locking."""
    deadline = datetime.now(UTC) + timedelta(seconds=ttl_seconds)
    units = await reserve_items(session, plan_id, order_id, 1, deadline)
    return units[0] if units else None


async def reserve_items(
    session: AsyncSession, plan_id: str, order_id: str, quantity: int, deadline: datetime
) -> list[InventoryItem]:
    """Lock one SKU in a single query, even when purchasing many units."""
    stmt = (
        select(InventoryItem)
        .where(InventoryItem.plan_id == plan_id, sellable_stock())
        .order_by(InventoryItem.expires_on.asc().nulls_last(), InventoryItem.created_at, InventoryItem.id)
        .limit(quantity)
        .with_for_update(skip_locked=True)
    )
    units = list(await session.scalars(stmt))
    if len(units) != quantity:
        return []
    ids = [item.id for item in units]
    async with session.begin_nested():
        claimed = await session.execute(
            update(InventoryItem)
            .where(InventoryItem.id.in_(ids), InventoryItem.status == "available")
            .values(order_id=order_id, reserved_until=deadline)
        )
        if claimed.rowcount != quantity:
            return []
        for item in units:
            item.status = "reserved"
            item.order_id = order_id
            item.reserved_until = deadline
    return units


async def release_item(session: AsyncSession, item: InventoryItem) -> None:
    item.status = "available"
    item.order_id = None
    item.reserved_until = None
