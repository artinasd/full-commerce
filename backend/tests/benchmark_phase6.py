"""Isolated Phase 6 performance, contention, reporting, and delivery benchmark."""

from __future__ import annotations

import asyncio
import os
import statistics
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import event, insert, select

from app.core.config import get_settings
from app.core.db import dispose_engine, get_engine, get_session_factory
from app.models import (
    InventoryItem,
    Order,
    OrderLine,
    Payment,
    Plan,
    Product,
    Shipment,
    User,
)
from app.services import inventory, merchant_reports, orders, shipping, worker


async def _measure_queries(label: str, coro_fn, repeats: int = 5):
    engine = get_engine()
    statements = 0

    def record(*args):
        nonlocal statements
        statements += 1

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    timings = []
    last_stmts = 0
    try:
        for i in range(repeats + 1):
            statements = 0
            start = time.perf_counter()
            await coro_fn()
            elapsed = (time.perf_counter() - start) * 1000
            if i > 0:
                timings.append(elapsed)
                last_stmts = statements
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record)
    print(
        f"  {label}: sql={last_stmts}, median={statistics.median(timings):.1f}ms, max={max(timings):.1f}ms",
        flush=True,
    )


async def run() -> None:
    with tempfile.TemporaryDirectory(prefix="hosh_p6_bench_") as tmp:
        db_path = Path(tmp) / "p6_bench.db"
        os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path.as_posix()}"
        os.environ["ENVIRONMENT"] = "development"
        os.environ["STORE_PROFILE"] = "retail"
        get_settings.cache_clear()
        await dispose_engine()

        from alembic.config import Config

        from alembic import command

        cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
        await asyncio.to_thread(command.upgrade, cfg, "head")

        engine = get_engine()
        factory = get_session_factory()
        print(f"Environment: dialect={engine.dialect.name}, profile=retail", flush=True)

        now = datetime.now(UTC)
        old = now - timedelta(days=120)
        async with factory() as db:
            # 1. Seed 200 historical paid orders + 300 old shipments + 100 recent shipments
            buyer = User(id="bench-buyer", email="bench@example.com", referral_code="BENCH001")
            db.add(buyer)
            db.add(Product(id="bp1", slug="bench-shirt", name="پیراهن بنچمارک"))
            db.add(
                Plan(
                    id="bv1",
                    product_id="bp1",
                    name="سایز M",
                    sku="BENCH-M",
                    fulfillment="physical",
                    price_irr=2_000_000,
                    cost_irr=1_100_000,
                )
            )
            await db.flush()
            order_rows = []
            line_rows = []
            ship_rows = []
            for i in range(400):
                oid = f"bo-{i:04d}"
                ts = old if i < 300 else (now - timedelta(days=2))
                order_rows.append(
                    dict(
                        id=oid,
                        user_id=buyer.id,
                        plan_id="bv1",
                        is_cart=True,
                        status="delivered",
                        payment_method="rial",
                        currency="IRR",
                        amount_irr=2_500_000,
                        created_at=ts,
                        paid_at=ts,
                        delivered_at=ts,
                    )
                )
                line_rows.append(
                    dict(
                        id=f"bl-{i:04d}",
                        order_id=oid,
                        position=1,
                        plan_id="bv1",
                        sku="BENCH-M",
                        product_name="پیراهن بنچمارک",
                        plan_name="سایز M",
                        currency="IRR",
                        amount=2_500_000,
                        amount_irr=2_500_000,
                        cost_irr=1_100_000,
                        freight=500_000,
                        tax=0,
                        fulfillment="physical",
                        status="delivered",
                        delivered_at=ts,
                    )
                )
                ship_rows.append(
                    dict(
                        order_id=oid,
                        encrypted_details="enc",
                        zone="IR",
                        tax_bps=0,
                        return_days=7,
                        shipping_snapshot={
                            "groups": {
                                "default": {
                                    "method_id": "tehran-scheduled",
                                    "slot_date": (now + timedelta(days=1)).date().isoformat(),
                                    "slot_id": "morning",
                                }
                            }
                        },
                    )
                )
            await db.execute(insert(Order), order_rows)
            await db.execute(insert(OrderLine), line_rows)
            await db.execute(insert(Shipment), ship_rows)

            # Hot-SKU inventory contention setup: 3 units for 10 concurrent reservations
            db.add(
                Plan(
                    id="hot-plan",
                    product_id="bp1",
                    name="موجودی محدود",
                    sku="HOT-1",
                    fulfillment="physical",
                    price_irr=1_000_000,
                )
            )
            await db.flush()
            await db.execute(
                insert(InventoryItem),
                [
                    dict(id=f"hu-{i}", plan_id="hot-plan", status="available", encrypted_payload="enc")
                    for i in range(3)
                ],
            )
            await db.commit()

        try:
            # Benchmark reporting & slot counts
            from app.services.preferences import preferences

            async def bench_report():
                async with factory() as db:
                    prefs = await preferences(db)
                    await merchant_reports.report(
                        db,
                        (now - timedelta(days=10)).date(),
                        now.date(),
                        prefs,
                    )

            async def bench_slots():
                async with factory() as db:
                    dates = [(now + timedelta(days=d)).date().isoformat() for d in range(5)]
                    counts = await shipping._slot_counts(db, "tehran-scheduled", dates)
                    # Horizon filter excludes the 300 orders from 120 days ago!
                    assert counts.get(((now + timedelta(days=1)).date().isoformat(), "morning"), 0) == 100

            async def bench_worker_purge():
                async with factory() as db:
                    await worker.purge_expired_records(db)

            await _measure_queries("merchant_report (400 orders, 10-day window)", bench_report)
            await _measure_queries("shipping._slot_counts (400 shipments, 65-day bound)", bench_slots)
            await _measure_queries("worker.purge_expired_records", bench_worker_purge)

            # Benchmark hot-SKU contention (10 concurrent reservations for 3 items)
            async def try_reserve(idx: int) -> bool:
                async with factory() as db:
                    try:
                        units = await inventory.reserve_items(
                            db, "hot-plan", f"contend-{idx}", 1, now + timedelta(minutes=10)
                        )
                        await db.commit()
                        return len(units) == 1
                    except Exception:
                        await db.rollback()
                        return False

            t0 = time.perf_counter()
            results = await asyncio.gather(*(try_reserve(i) for i in range(10)))
            elapsed_ms = (time.perf_counter() - t0) * 1000
            async with factory() as db:
                reserved = list(
                    await db.scalars(
                        select(InventoryItem.id).where(
                            InventoryItem.plan_id == "hot-plan", InventoryItem.status == "reserved"
                        )
                    )
                )
            print(
                f"  hot_sku_contention (10 buyers -> 3 units): winners={sum(results)}, "
                f"db_reserved={len(reserved)}, elapsed={elapsed_ms:.1f}ms",
                flush=True,
            )
            assert sum(results) == len(reserved) and 1 <= len(reserved) <= 3

            # Benchmark mark_paid idempotency under concurrent replay
            async with factory() as db:
                o = Order(
                    id="idem-order",
                    user_id="bench-buyer",
                    plan_id="bv1",
                    status="pending_payment",
                    payment_method="rial",
                    currency="IRR",
                    amount_irr=1_000_000,
                    payment_deadline=now + timedelta(minutes=10),
                )
                p = Payment(
                    id="idem-pay",
                    order_id="idem-order",
                    user_id="bench-buyer",
                    gateway="rial",
                    amount=1_000_000,
                    currency="IRR",
                    status="pending",
                    authority="AUTH-IDEM-1",
                    payload={},
                )
                db.add_all([o, p])
                await db.commit()

            async def replay_settle():
                async with factory() as db:
                    pay = await db.get(Payment, "idem-pay")
                    try:
                        await orders.mark_paid(db, pay, reference="REF-1", settlement_id="REF-1")
                        return True
                    except Exception:
                        await db.rollback()
                        return False

            t0 = time.perf_counter()
            settle_res = await asyncio.gather(*(replay_settle() for _ in range(5)))
            print(
                f"  payment_settle_idempotency (5 concurrent): ok={sum(settle_res)}, "
                f"elapsed={(time.perf_counter() - t0) * 1000:.1f}ms",
                flush=True,
            )
        finally:
            await dispose_engine()
            get_settings.cache_clear()


if __name__ == "__main__":
    asyncio.run(run())
