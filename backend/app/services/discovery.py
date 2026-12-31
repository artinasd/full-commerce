"""One filtered set of purchasable variants drives pages, totals and facets.

SQL does all filtering, sorting and counting. Only one page goes through the
product serializer. Buyer-specific state is never read, and stock is live.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import (
    BigInteger,
    String,
    and_,
    case,
    cast,
    false,
    func,
    literal,
    literal_column,
    or_,
    select,
    text,
    union_all,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.money import MAX_IRR
from app.models import (
    Attribute,
    AttributeValue,
    Brand,
    Category,
    Collection,
    CollectionProduct,
    InventoryItem,
    Order,
    OrderLine,
    Plan,
    Product,
    ProductCategory,
    Review,
    VariantOption,
)
from app.schemas.schemas import ProductOut
from app.services import grocery
from app.services.catalog import public_offer, serialize_products, visible_fulfillments
from app.services.courses import published_plan
from app.services.inventory import sellable_stock
from app.services.normalization import FROM, TO, normalize

Slug = Annotated[str, Field(max_length=80, pattern=r"^[a-z0-9-]*$")]
Pair = Annotated[str, Field(max_length=512, pattern=r"^[^\x00]+$")]
Price = Annotated[int, Field(ge=0, le=MAX_IRR)]


class Filters(BaseModel):
    q: str = Field("", max_length=120)
    category: Slug = ""
    brand: Slug = ""
    collection: Slug = ""
    min_price: Price | None = None
    max_price: Price | None = None
    available: bool = False
    discount: bool = False
    facets: bool = True
    attr: list[Pair] = Field(default_factory=list, max_length=24)
    option: list[Pair] = Field(default_factory=list, max_length=24)
    sort: Literal["relevance", "price_asc", "price_desc", "popularity", "rating", "date", "stock"] = (
        "relevance"
    )
    page: int = Field(1, ge=1, le=1_000_000)
    page_size: int = Field(24, ge=1, le=60)


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int


class Facets(BaseModel):
    categories: dict[str, int] = Field(default_factory=dict)
    brands: dict[str, int] = Field(default_factory=dict)
    attributes: dict[str, dict[str, int]] = Field(default_factory=dict)
    options: dict[str, dict[str, int]] = Field(default_factory=dict)
    available: int = 0
    discount: int = 0


class Results(Page[ProductOut]):
    total_stock: int | None
    facets: Facets | None


class Suggestion(BaseModel):
    name: str
    slug: str


def _pairs(values: list[str]) -> dict[str, set[str]]:
    groups = defaultdict(set)
    for pair in values:
        key, _, value = pair.partition(":")
        if not key or not value:
            raise HTTPException(422, "Expected key:value")
        groups[key].add(value)
    return groups


def _category_paths():
    """Only paths rooted in visible categories, with visible intermediate nodes."""
    nodes = select(Category.id, Category.parent_id, Category.slug).where(Category.is_active)
    visible = nodes.where(Category.parent_id.is_(None)).cte("visible", recursive=True)
    visible = visible.union_all(nodes.join(visible, visible.c.id == Category.parent_id))
    paths = select(visible.c.id, visible.c.slug).cte("paths", recursive=True)
    return paths.union_all(select(visible.c.id, paths.c.slug).join(paths, visible.c.parent_id == paths.c.id))


def _public():
    return (Product.is_active, Plan.is_active, Plan.fulfillment.in_(visible_fulfillments()))


def _stock():
    units = (
        select(func.count())
        .where(InventoryItem.plan_id == Plan.id, sellable_stock())
        .correlate(Plan)
        .scalar_subquery()
    )
    return case((Plan.fulfillment != "download", grocery.stock_expression(units)),
                (Plan.asset_id.is_not(None) | published_plan(), 1), else_=0)


def _matches(column, word: str, fuzzy: bool):
    condition = column.contains(word, autoescape=True)
    if fuzzy and len(word) >= 4 and word.isalpha():
        # pg_trgm's word similarity, with the indexed document on the left.
        condition |= column.bool_op("%>")(word)
    return condition


async def _can_relax(session: AsyncSession, query: str) -> bool:
    """Keep exact hits precise. Only tolerate a spelling mistake when nothing matches."""
    if session.get_bind().dialect.name != "postgresql":
        return False
    if not any(len(word) >= 4 and word.isalpha() for word in normalize(query).split()):
        return False
    return bool(await session.scalar(text("SELECT to_regoperator('%>(text,text)') IS NOT NULL")))


async def _search_terms(session: AsyncSession, query: str, fuzzy: bool, *, titles_only: bool = False):
    """Match each word against product text or the *same* variant across words."""
    words = normalize(query).split()
    if not words:
        return [], literal(0)
    if "\x00" in query or len(words) > 12:
        raise HTTPException(422, "Use at most 12 search terms")
    postgres = session.get_bind().dialect.name == "postgresql"
    if not postgres:
        connection = await session.connection()
        await connection.run_sync(
            lambda conn: conn.connection.create_function(
                "catalog_normalize", 1, normalize, deterministic=True
            )
        )

    def fold(column):
        if not postgres:
            return func.catalog_normalize(column, type_=String)
        # Match the functional GIN indexes. Only module constants are SQL literals.
        return func.lower(
            func.translate(column, literal_column(f"'{FROM}'"), literal_column(f"'{TO}'")), type_=String
        )

    flags = get_settings().store.commerce
    space = literal_column("' '", String)
    empty = literal_column("''", String)
    body = fold(Product.name + space + Product.tagline + space + Product.slug + space + Product.description)
    if titles_only:
        # PostgreSQL can intersect posting lists for all terms in the same index.
        # Check the title too, so unrelated description hits don't outrank variants.
        name = fold(Product.name)
        conditions = [
            and_(body.contains(w, autoescape=True), name.contains(w, autoescape=True)) for w in words
        ]
        return conditions, case((name == " ".join(words), 1), else_=0)
    label = Plan.name + space + func.coalesce(Plan.sku, empty)
    variant = fold(label + space + func.coalesce(Plan.barcode, empty) if flags.variants else label)
    terms = []
    # Selective numeric identifiers first, then longer words. Probe additional
    # terms directly on the remaining rows instead of rescanning all documents.
    for i, word in enumerate(sorted(set(words), key=lambda w: (not w.isnumeric(), -len(w), w))):
        # Separate indexable subqueries keep a product/variant OR from forcing a joined table scan.
        sources = [
            _matches(body, word, fuzzy)
            if i
            else Product.id.in_(select(Product.id).where(_matches(body, word, fuzzy))),
            _matches(variant, word, fuzzy)
            if i
            else Plan.id.in_(select(Plan.id).where(_matches(variant, word, fuzzy))),
        ]
        if flags.brands:
            sources.append(
                Product.brand_id.in_(
                    select(Brand.id).where(Brand.is_active, _matches(fold(Brand.name), word, fuzzy))
                )
            )
            sources.append(and_(Product.brand_id.is_(None), _matches(fold(Product.brand), word, False)))
        if flags.attributes:
            sources.append(
                Product.id.in_(
                    select(AttributeValue.product_id)
                    .join(Attribute)
                    .where(Attribute.searchable, _matches(fold(AttributeValue.value), word, False))
                )
            )
        if flags.variants:
            sources.append(
                Plan.id.in_(
                    select(VariantOption.plan_id).where(_matches(fold(VariantOption.value), word, False))
                )
            )
        terms.append(or_(*sources))
    phrase = " ".join(words)
    name = fold(Product.name)
    score = case(
        (name == phrase, 5),
        (name.startswith(phrase, autoescape=True), 4),
        (name.contains(phrase, autoescape=True), 3),
        (variant.contains(phrase, autoescape=True), 2),
        (body.contains(phrase, autoescape=True), 1),
        else_=0,
    )
    return terms, score


async def _candidates(session: AsyncSession, filters: Filters, paths, fuzzy: bool):
    store = get_settings().store
    flags = store.commerce
    terms, score = await _search_terms(session, filters.q, fuzzy)
    stock = _stock()
    discounted = Plan.compare_at_price_irr > Plan.price_irr
    price = (
        cast(func.round(Plan.price_usdt * 100), BigInteger) if store.currency == "USDT" else Plan.price_irr
    )

    rules = {}
    if filters.collection:
        if not flags.collections:
            raise HTTPException(404, "Collections disabled")
        group = await session.scalar(
            select(Collection).where(Collection.slug == filters.collection, Collection.is_active)
        )
        if group is None:
            terms.append(false())
        elif (group.rules.get("category") and not flags.categories) or (
            group.rules.get("brand") and not flags.brands
        ):
            terms.append(false())
        elif group.rules:
            rules = group.rules
        else:
            terms.append(
                Product.id.in_(
                    select(CollectionProduct.product_id).where(CollectionProduct.collection_id == group.id)
                )
            )
    if (filters.option and not flags.variants) or (filters.attr and not flags.attributes):
        raise HTTPException(404, "Filter disabled")
    for key, values in _pairs(filters.attr).items():
        terms.append(
            Product.id.in_(
                select(AttributeValue.product_id)
                .join(Attribute)
                .where(Attribute.slug == key, Attribute.filterable, AttributeValue.value.in_(values))
            )
        )
    for key, values in _pairs(filters.option).items():
        terms.append(
            Plan.id.in_(
                select(VariantOption.plan_id).where(
                    VariantOption.axis == key, VariantOption.value.in_(values)
                )
            )
        )
    # Collection rules constrain the results even when shoppers apply a different filter.
    for category in {filters.category, rules.get("category")} - {None, ""}:
        if not flags.categories:
            raise HTTPException(404, "Categories disabled")
        terms.append(
            Product.id.in_(
                select(ProductCategory.product_id)
                .join(paths, paths.c.id == ProductCategory.category_id)
                .where(paths.c.slug == category)
            )
        )
    for brand in {filters.brand, rules.get("brand")} - {None, ""}:
        if not flags.brands:
            raise HTTPException(404, "Brands disabled")
        terms.append(Product.brand_id.in_(select(Brand.id).where(Brand.is_active, Brand.slug == brand)))
    for amount, low, high in [
        (price, filters.min_price, filters.max_price),
        (Plan.price_irr, rules.get("min_price"), rules.get("max_price")),
    ]:
        if low is not None:
            terms.append(amount >= low)
        if high is not None:
            terms.append(amount <= high)
    if filters.discount or rules.get("discount"):
        terms.append(discounted)
    if filters.available or rules.get("available"):
        terms.append(stock > 0)

    return (
        select(
            Product.id.label("product"),
            Plan.id.label("plan"),
            price.label("price"),
            score.label("score"),
            stock.label("stock"),
            case((discounted, 1), else_=0).label("discount"),
        )
        .join(Plan, Plan.product_id == Product.id)
        .where(*_public(), *terms)
        .cte("matches")
    )


def _product_page(matches, filters: Filters):
    m = matches.c
    products = (
        select(
            m.product,
            func.max(m.score).label("score"),
            func.sum(m.stock).label("stock"),
            func.max(m.discount).label("discount"),
            func.coalesce(func.min(m.price).filter(m.stock > 0), func.min(m.price)).label("price"),
        )
        .group_by(m.product)
        .cte("results")
    )
    p = products.c
    ordering = {
        "price_asc": p.price.asc(),
        "price_desc": p.price.desc(),
        "date": Product.created_at.desc(),
        "stock": p.stock.desc(),
        "relevance": p.score.desc(),
    }
    if filters.sort == "popularity":
        sales = (
            select(func.count())
            .select_from(OrderLine)
            .join(Plan, Plan.id == OrderLine.plan_id)
            .join(Order, Order.id == OrderLine.order_id)
            .where(
                Plan.product_id == p.product,
                Order.paid_at.is_not(None),
                Order.status.in_(
                    (
                        "paid",
                        "processing",
                        "partially_shipped",
                        "shipped",
                        "delivered",
                        "return_pending",
                        "partially_refunded",
                    )
                ),
                OrderLine.refunded_at.is_(None),
            )
        )
        ordering["popularity"] = sales.scalar_subquery().desc()
    if filters.sort == "rating":
        if "reviews" not in get_settings().store.features:
            raise HTTPException(404, "Reviews disabled")
        rating = select(func.avg(Review.rating)).where(
            Review.product_id == p.product, Review.status == "published"
        )
        ordering["rating"] = rating.scalar_subquery().desc().nulls_last()
    order = (ordering[filters.sort], Product.sort_order, Product.created_at, p.product)
    page = (
        select(p.product, func.row_number().over(order_by=order).label("position"))
        .join(Product, Product.id == p.product)
        .order_by(*order)
        .offset((filters.page - 1) * filters.page_size)
        .limit(filters.page_size)
        .cte("page")
    )
    return products, page


def _facet_query(matches, paths, filters: Filters):
    """Emit four-column rows to keep all aggregate counts in one database snapshot."""
    flags = get_settings().store.commerce
    products, page = _product_page(matches, filters)
    p, m = products.c, matches.c
    empty = literal("")
    sections = [
        select(literal("item"), m.product, m.plan, page.c.position).join(page, page.c.product == m.product),
        select(literal("total"), empty, empty, func.count()).select_from(products),
        select(literal("stock"), empty, empty, func.sum(p.stock)),
        select(literal("available"), empty, empty, func.count().filter(p.stock > 0)),
        select(literal("discount"), empty, empty, func.sum(p.discount)),
    ]
    if filters.facets and flags.brands:
        sections.append(
            select(literal("brand"), Brand.slug, empty, func.count())
            .select_from(products)
            .join(Product, Product.id == p.product)
            .join(Brand, Brand.id == Product.brand_id)
            .where(Brand.is_active)
            .group_by(Brand.slug)
        )
    if filters.facets and flags.categories:
        assignments = (
            select(paths.c.slug, p.product)
            .select_from(products)
            .join(ProductCategory, ProductCategory.product_id == p.product)
            .join(paths, paths.c.id == ProductCategory.category_id)
            .distinct()
            .subquery()
        )
        sections.append(
            select(literal("category"), assignments.c.slug, empty, func.count()).group_by(assignments.c.slug)
        )
    if filters.facets and flags.attributes:
        sections.append(
            select(literal("attribute"), Attribute.slug, AttributeValue.value, func.count())
            .select_from(products)
            .join(AttributeValue, AttributeValue.product_id == p.product)
            .join(Attribute, Attribute.id == AttributeValue.attribute_id)
            .where(Attribute.filterable)
            .group_by(Attribute.slug, AttributeValue.value)
        )
    if filters.facets and flags.variants:
        options = (
            select(VariantOption.axis, VariantOption.value, m.product)
            .select_from(matches)
            .join(VariantOption, VariantOption.plan_id == m.plan)
            .distinct()
            .subquery()
        )
        sections.append(
            select(literal("option"), options.c.axis, options.c.value, func.count()).group_by(
                options.c.axis, options.c.value
            )
        )
    return union_all(*sections)


async def discover(session: AsyncSession, filters: Filters, *, fuzzy: bool = False) -> Results:
    # Home and editorial slots need only the featured product page. Avoid
    # expanding the whole catalog to count stock and compute unused facets.
    if not filters.facets and filters == Filters(
        page=filters.page, page_size=filters.page_size, facets=False
    ):
        statement = _public_products()
        total = await session.scalar(select(func.count()).select_from(statement.subquery()))
        products = await session.scalars(
            statement.order_by(Product.sort_order, Product.created_at, Product.id)
            .offset((filters.page - 1) * filters.page_size)
            .limit(filters.page_size)
        )
        return Results(
            items=await serialize_products(session, list(products)),
            total=total,
            page=filters.page,
            page_size=filters.page_size,
            facets=None,
            total_stock=None,
        )
    paths = _category_paths()
    matches = await _candidates(session, filters, paths, fuzzy)
    rows = await session.execute(_facet_query(matches, paths, filters))
    facets = Facets()
    result = Results(
        total=0, items=[], facets=facets, total_stock=0, page=filters.page, page_size=filters.page_size
    )
    positions = {}
    selected = set()
    for section, key, value, number in rows:
        count = int(number or 0)
        match section:
            case "item":
                positions[key] = count
                selected.add(value)
            case "total":
                result.total = count
            case "stock":
                result.total_stock = count
            case "available":
                facets.available = count
            case "discount":
                facets.discount = count
            case "brand":
                facets.brands[key] = count
            case "category":
                facets.categories[key] = count
            case "attribute":
                facets.attributes.setdefault(key, {})[value] = count
            case "option":
                facets.options.setdefault(key, {})[value] = count
    if not result.total and not fuzzy and await _can_relax(session, filters.q):
        return await discover(session, filters, fuzzy=True)
    if positions:
        products = list(
            await session.scalars(select(Product).where(Product.id.in_(positions), Product.is_active))
        )
        products.sort(key=lambda product: positions[product.id])
        for item in await serialize_products(session, products):
            item.plans = [plan for plan in item.plans if plan.id in selected]
            if not item.plans:
                continue
            item.stock = sum(plan.stock for plan in item.plans)
            priced = [plan for plan in item.plans if plan.stock] or item.plans
            item.min_price_irr = min(plan.price_irr for plan in priced)
            result.items.append(item)
    if not filters.facets:
        result.facets = None
        result.total_stock = None
    return result


async def suggestions(session: AsyncSession, query: str, *, fuzzy: bool = False) -> list[Suggestion]:
    if not normalize(query):
        return []
    if not fuzzy:
        terms, score = await _search_terms(session, query, False, titles_only=True)
        titles = (
            _public_products()
            .with_only_columns(Product.name, Product.slug)
            .where(*terms)
            .order_by(score.desc(), Product.sort_order, Product.slug)
            .limit(8)
        )
        rows = [Suggestion(name=name, slug=slug) for name, slug in await session.execute(titles)]
        if rows:
            return rows
    terms, score = await _search_terms(session, query, fuzzy)
    statement = (
        select(Product.name, Product.slug)
        .join(Plan, Plan.product_id == Product.id)
        .where(*_public(), *terms)
        .group_by(Product.id, Product.name, Product.slug, Product.sort_order)
        .order_by(func.max(score).desc(), Product.sort_order, Product.slug)
        .limit(8)
    )
    rows = [Suggestion(name=name, slug=slug) for name, slug in await session.execute(statement)]
    if not rows and not fuzzy and await _can_relax(session, query):
        return await suggestions(session, query, fuzzy=True)
    return rows


def _public_products():
    return select(Product).where(public_offer())


async def slugs(session: AsyncSession, page: int, page_size: int) -> Page[str]:
    statement = _public_products().with_only_columns(Product.slug)
    total = await session.scalar(select(func.count()).select_from(statement.subquery()))
    items = await session.scalars(
        statement.order_by(Product.slug).offset((page - 1) * page_size).limit(page_size)
    )
    return Page[str](items=list(items), total=total, page=page, page_size=page_size)
