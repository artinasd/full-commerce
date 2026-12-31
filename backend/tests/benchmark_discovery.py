"""Reproducible, rollback-only discovery benchmark on a disposable migrated *_bench database."""

import argparse
import asyncio
import statistics
import time

from sqlalchemy import event, insert, select, text

from app.core.config import get_settings
from app.core.db import dispose_engine, get_engine, get_session_factory
from app.models import (
    Attribute,
    AttributeValue,
    Brand,
    Category,
    InventoryItem,
    Plan,
    Product,
    ProductCategory,
    VariantOption,
)
from app.services.discovery import Filters, discover, suggestions


async def populate(db, count: int):
    await db.execute(insert(Attribute), [dict(id="fabric", name="جنس", slug="fabric", kind="text")])
    await db.execute(insert(Brand), [dict(id=f"b{i}", slug=f"b{i}", name=f"برند {i}") for i in range(40)])
    await db.execute(insert(Category), [dict(id="clothes", slug="clothes", name="پوشاک")])
    await db.execute(
        insert(Category),
        [dict(id=f"c{i}", slug=f"c{i}", name=f"گروه {i}", parent_id="clothes") for i in range(20)],
    )
    for start in range(0, count, 500):
        numbers = range(start, min(start + 500, count))
        await db.execute(
            insert(Product),
            [
                dict(
                    id=f"p{i}",
                    slug=f"item-{i}",
                    name=f"پيراهن کلاسیک {i}",
                    brand_id=f"b{i % 40}",
                    tagline="دوخت ایران",
                    description="پارچه نرم و سبک با آستین بلند",
                )
                for i in numbers
            ],
        )
        await db.execute(
            insert(Plan),
            [
                dict(
                    id=f"v{i}{j}",
                    product_id=f"p{i}",
                    name=f"مدل {j}",
                    fulfillment="physical",
                    sku=f"sku-{i}-{j}",
                    options={"size": size},
                    price_irr=7000000 + i * 10000 + j * 5000,
                    compare_at_price_irr=16000000 if i % 4 else None,
                )
                for i in numbers
                for j, size in enumerate(("M", "L"))
            ],
        )
        await db.execute(
            insert(ProductCategory), [dict(product_id=f"p{i}", category_id=f"c{i % 20}") for i in numbers]
        )
        await db.execute(
            insert(AttributeValue),
            [
                dict(product_id=f"p{i}", attribute_id="fabric", value="پنبه" if i % 3 else "کتان")
                for i in numbers
            ],
        )
        await db.execute(
            insert(VariantOption),
            [
                dict(plan_id=f"v{i}{j}", axis="size", value=size)
                for i in numbers
                for j, size in enumerate(("M", "L"))
            ],
        )
        await db.execute(
            insert(InventoryItem),
            [
                dict(plan_id=f"v{i}{j}", status="available", encrypted_payload="synthetic-benchmark")
                for i in numbers
                for j in range(2)
            ],
        )


async def main(count: int, repeats: int):
    engine = get_engine()
    if get_settings().is_production or not (engine.url.database or "").endswith("_bench"):
        raise ValueError("Use an isolated migrated development database ending in _bench")
    async with get_session_factory()() as db:
        if await db.scalar(select(Product.id).limit(1)):
            raise ValueError("Use an empty database")
        await populate(db, count)
        if engine.dialect.name == "postgresql":
            for table in (Product, Plan, VariantOption, ProductCategory, AttributeValue, InventoryItem):
                await db.execute(text("ANALYZE " + table.__tablename__))
        statements = 0

        @event.listens_for(engine.sync_engine, "before_cursor_execute")
        def record(*args):
            nonlocal statements
            statements += 1

        queries = {
            "featured": Filters(facets=False, page_size=8),
            "browse": Filters(),
            "filtered": Filters(
                category="clothes",
                option=["size:M"],
                attr=["fabric:کتان"],
                available=True,
                min_price=8000000,
                sort="price_desc",
            ),
            "normalized": Filters(q="پیرآهن ۹۸۷۶"),
            "suggest": None,
        }
        print(f"{engine.dialect.name} {count} products, {count * 2} variants, {repeats} samples after warmup")
        for label, query in queries.items():
            timings = []
            for _ in range(repeats + 1):
                statements = 0
                start = time.perf_counter()
                if query:
                    page = await discover(db, query)
                    if label == "browse":
                        assert page.total == count and page.total_stock == count * 2
                    records = page.total
                    body = page.model_dump_json()
                else:
                    rows = await suggestions(db, "پيراهن ۹۸۷۶")
                    records = len(rows)
                    body = "".join(row.model_dump_json() for row in rows)
                timings.append(1000 * (time.perf_counter() - start))
            samples = timings[1:]
            print(
                f"{label}: {records} matches, {statements} statements, {len(body.encode())} bytes, "
                f"median {statistics.median(samples):.1f} ms, max {max(samples):.1f} ms",
                flush=True,
            )
        await db.rollback()
    await dispose_engine()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=10_000)
    parser.add_argument("--repeats", type=int, default=10)
    args = parser.parse_args()
    asyncio.run(main(args.count, args.repeats))
