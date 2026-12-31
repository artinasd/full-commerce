from __future__ import annotations

from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import and_, delete, distinct, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.experience import ExperienceItem, ProductRelationship
from app.models.models import (
    Category,
    InventoryItem,
    Order,
    OrderLine,
    Plan,
    Product,
    ProductCategory,
    Shipment,
    User,
    utcnow,
)
from app.schemas.schemas import ProductOut
from app.services import catalog, courses, inventory

FEATURE = "customer_experience"
WISHLIST_LIMIT = 100
CONFIRMED = ("paid", "delivered", "partially_refunded")


def enabled() -> bool:
    return FEATURE in get_settings().store.features


async def require_experience() -> None:
    if not enabled():
        raise HTTPException(404, "Not found")


async def product_id_by_slug(session: AsyncSession, slug: str) -> str:
    product_id = await session.scalar(select(Product.id).where(Product.slug == slug, catalog.public_offer()))
    if product_id is None:
        raise HTTPException(404, "محصول پیدا نشد")
    return product_id


async def customer_lock(session: AsyncSession, user_id: str) -> None:
    # A no-op write locks the owner row on PostgreSQL and starts the write
    # transaction on SQLite before checking counts or creating an owned row.
    await session.execute(update(User).where(User.id == user_id).values(session_version=User.session_version))


async def hydrate(session: AsyncSession, ids: list[str]) -> list[ProductOut]:
    if not ids:
        return []
    products = list(await session.scalars(select(Product).where(Product.id.in_(ids), catalog.public_offer())))
    keyed = {item.id: item for item in await catalog.serialize_products(session, products)}
    return [keyed[key] for key in dict.fromkeys(ids) if key in keyed]


async def wishlist(session: AsyncSession, user_id: str) -> list[ProductOut]:
    ids = list(await session.scalars(
        select(ExperienceItem.product_id).where(ExperienceItem.user_id == user_id)
        .order_by(ExperienceItem.created_at.desc(), ExperienceItem.product_id).limit(WISHLIST_LIMIT)
    ))
    return await hydrate(session, ids)


async def save_wishlist(session: AsyncSession, user_id: str, ids: list[str]) -> None:
    await customer_lock(session, user_id)
    current = set(await session.scalars(
        select(ExperienceItem.product_id).where(ExperienceItem.user_id == user_id)
    ))
    pending = set(await session.scalars(
        select(Product.id).where(Product.id.in_(set(ids) - current), catalog.public_offer())
    ))
    if len(current) + len(pending) > WISHLIST_LIMIT:
        raise HTTPException(409, "فهرست علاقه‌مندی‌ها حداکثر ۱۰۰ محصول دارد")
    session.add_all(ExperienceItem(user_id=user_id, product_id=key) for key in dict.fromkeys(ids) if key in pending)
    await session.commit()


async def remove_wishlist(session: AsyncSession, user_id: str, product_id: str) -> None:
    await customer_lock(session, user_id)
    await session.execute(delete(ExperienceItem).where(
        ExperienceItem.user_id == user_id, ExperienceItem.product_id == product_id
    ))
    await session.commit()


def in_stock():
    available_inventory = select(InventoryItem.id).where(
        InventoryItem.plan_id == Plan.id, inventory.sellable_stock()
    ).exists()
    return Product.is_active & Product.plans.any(and_(
        Plan.is_active,
        Plan.fulfillment.in_(catalog.visible_fulfillments()),
        or_(
            and_(Plan.fulfillment == "download", Plan.asset_id.is_not(None) | courses.published_plan()),
            and_(Plan.fulfillment != "download", available_inventory),
        ),
    ))


async def shared_category_ids(session: AsyncSession, product_id: str, exclude: list[str], limit: int) -> list[str]:
    if limit <= 0 or not get_settings().store.commerce.categories:
        return []
    categories = [category.id for category in catalog.visible_categories(list(await session.scalars(select(Category))))]
    source = select(ProductCategory.category_id).where(
        ProductCategory.product_id == product_id, ProductCategory.category_id.in_(categories)
    )
    overlap = func.count()
    return list(await session.scalars(
        select(Product.id).join(ProductCategory, ProductCategory.product_id == Product.id)
        .where(Product.id.not_in([product_id, *exclude]), ProductCategory.category_id.in_(source), in_stock())
        .group_by(Product.id).order_by(overlap.desc(), Product.id).limit(limit)
    ))


async def co_purchase_ids(session: AsyncSession, product_id: str) -> list[str]:
    # Use distinct confirmed orders and buyers. Avoid single-buyer activity
    # disclosure and exclude refunded/returned units from both sides.
    source = (
        select(Order.id).join(OrderLine, OrderLine.order_id == Order.id).join(Plan, Plan.id == OrderLine.plan_id)
        .where(
            Order.is_cart, Order.status.in_(CONFIRMED), Order.paid_at >= utcnow() - timedelta(days=365),
            Plan.product_id == product_id, OrderLine.refunded_at.is_(None), OrderLine.returned_at.is_(None),
            ~Order.shipment.has(Shipment.guest_digest.is_not(None)),
        )
        .group_by(Order.id, Order.paid_at).order_by(Order.paid_at.desc(), Order.id).limit(1000)
    )
    count = func.count(distinct(Order.id))
    return list(await session.scalars(
        select(Product.id).select_from(Order).join(OrderLine, OrderLine.order_id == Order.id)
        .join(Plan, Plan.id == OrderLine.plan_id).join(Product, Product.id == Plan.product_id)
        .where(
            Order.id.in_(source), Product.id != product_id, in_stock(),
            OrderLine.refunded_at.is_(None), OrderLine.returned_at.is_(None),
        )
        .group_by(Product.id).having(count >= 2, func.count(distinct(Order.user_id)) >= 2)
        .order_by(count.desc(), Product.id).limit(6)
    ))


async def recommendations(session: AsyncSession, product_id: str) -> dict[str, list[ProductOut]]:
    curated = {"related": [], "complementary": []}
    for kind, related in await session.execute(
        select(ProductRelationship.kind, ProductRelationship.related_id)
        .join(Product, Product.id == ProductRelationship.related_id)
        .where(ProductRelationship.product_id == product_id, in_stock())
        .order_by(Product.sort_order, Product.id)
    ):
        curated[kind].append(related)
    related = curated["related"][:6]
    complementary = curated["complementary"][:6]
    related += await shared_category_ids(session, product_id, related + complementary, 6 - len(related))
    ids_by_kind = dict(related=related, complementary=complementary, together=await co_purchase_ids(session, product_id))
    products = {p.id: p for p in await hydrate(session, [v for ids in ids_by_kind.values() for v in ids]) if p.stock}
    return {kind: [products[key] for key in ids if key in products] for kind, ids in ids_by_kind.items()}
