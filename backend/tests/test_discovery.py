"""Public browse contract including query normalization and same-SKU semantics."""

import pytest
import pytest_asyncio

from app.core.config import get_settings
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
    User,
    VariantOption,
)
from app.models.models import utcnow
from app.services.normalization import normalize


@pytest_asyncio.fixture
async def goods(session):
    session.add_all(
        [
            Category(id="root", slug="clothing", name="لباس"),
            Brand(id="brand", slug="ava", name="آوا"),
            Collection(id="picks", slug="picks", name="گزیده"),
            Collection(
                slug="sale", name="حراج", rules={"category": "clothing", "brand": "ava", "discount": True}
            ),
            Attribute(id="material", slug="material", name="جنس", kind="multi"),
            Attribute(id="info", slug="info", name="راهنما", kind="text", filterable=False, searchable=False),
            User(id="user", referral_code="test", email="shopper@example.com"),
        ]
    )
    await session.flush()
    session.add_all(
        [
            Category(id="child", slug="coats", name="کت", parent_id="root"),
            Product(id="coat", slug="coat", name="کتِ پشمي ۴٢", brand_id="brand", sort_order=0),
            Product(id="file", slug="file", name="الگوی دوخت", sort_order=1),
            Product(id="draft", slug="draft", name="مخفی", is_active=False),
        ]
    )
    await session.flush()
    for pid, color, size, price in (
        ("red-s", "red", "S", 500),
        ("red-m", "red", "M", 400),
        ("blue-s", "blue", "S", 600),
    ):
        session.add(
            Plan(
                id=pid,
                product_id="coat",
                name=pid,
                fulfillment="physical",
                price_irr=price * 10_000_000,
                compare_at_price_irr=7_000_000_000 if color == "blue" else None,
                options={"color": color, "size": size},
            )
        )
        await session.flush()
        session.add_all(
            [
                VariantOption(plan_id=pid, axis="color", value=color),
                VariantOption(plan_id=pid, axis="size", value=size),
            ]
        )
        if size == "S":
            session.add(InventoryItem(plan_id=pid, encrypted_payload="fixture"))
    session.add_all(
        [
            Plan(
                id="digital",
                product_id="file",
                name="PDF",
                fulfillment="download",
                price_irr=900_000,
                asset_id="sample",
            ),
            Plan(product_id="draft", name="پیش‌نویس", price_irr=100_000),
            Plan(product_id="coat", name="پیش‌نویس", is_active=False, price_irr=100_000),
            ProductCategory(product_id="coat", category_id="root"),
            ProductCategory(product_id="coat", category_id="child"),
            CollectionProduct(product_id="file", collection_id="picks"),
            AttributeValue(product_id="coat", attribute_id="material", value="پنبه"),
            AttributeValue(product_id="coat", attribute_id="material", value="نایلون"),
            AttributeValue(product_id="coat", attribute_id="info", value="چرم"),
            Review(product_id="file", user_id="user", rating=4),
            Review(product_id="coat", user_id="user", rating=5, status="hidden"),
        ]
    )
    await session.commit()


@pytest.fixture
def search(client, goods):
    async def get(**params):
        response = await client.get("/api/catalog/search", params=params)
        assert response.status_code == 200, response.text
        return response.json()

    return get


async def test_same_variant_filters_and_distinct_facets(search):
    results = await search(page_size=1)
    assert results["total"] == 2 and results["total_stock"] == 3
    assert len(results["items"]) == 1
    assert results["facets"] == {
        "available": 2,
        "discount": 1,
        "brands": {"ava": 1},
        "categories": {"clothing": 1, "coats": 1},
        "attributes": {"material": {"پنبه": 1, "نایلون": 1}},
        "options": {"color": {"red": 1, "blue": 1}, "size": {"M": 1, "S": 1}},
    }
    assert not (await search(option=["color:blue", "size:M"]))["total"]
    assert not (await search(option="size:M", available=True))["total"]
    assert not (await search(option="color:red", discount=True))["total"]
    assert not (await search(attr="info:چرم"))["total"]
    page = await search(
        category="clothing",
        brand="ava",
        option=["size:M", "size:S"],
        min_price=5_100_000_000,
        attr="material:پنبه",
        available=True,
    )
    assert page["facets"]["options"] == {"color": {"blue": 1}, "size": {"S": 1}}
    assert [plan["id"] for plan in page["items"][0]["plans"]] == ["blue-s"]
    assert page["items"][0]["min_price_irr"] == 6_000_000_000


async def test_search_terms_suggestions_and_sitemap(client, search):
    assert normalize("  كِتاب‌ ۱۲٣ ") == "کتاب 123"
    for query in ("کت پشمی 42", "پشمي ٤۲", "نایلون", "آوا", "red-m"):
        assert (await search(q=query))["total"] == 1
    for query in ("پیش‌نویس", "چرم", "%", "_", "مخفی"):
        assert (await search(q=query))["total"] == 0
    assert (await client.get("/api/catalog/suggest", params={"q": "پشمی 42"})).json() == [
        {"slug": "coat", "name": "کتِ پشمي ۴٢"}
    ]
    assert (await client.get("/api/catalog/slugs?page_size=1&page=2")).json() == {
        "total": 2,
        "page_size": 1,
        "page": 2,
        "items": ["file"],
    }


async def test_collections_visibility_and_disabled_capabilities(session, search, client, monkeypatch):
    assert (await search(collection="sale"))["items"][0]["plans"][0]["id"] == "blue-s"
    assert (await search(collection="picks"))["items"][0]["slug"] == "file"
    assert not (await search(collection="sale", max_price=5_000_000_000))["total"]
    root = await session.get(Category, "root")
    root.is_active = False
    await session.commit()
    assert not (await search(category="coats"))["total"]
    assert not (await search())["facets"]["categories"]
    store = get_settings().store
    caps = store.commerce.model_copy(
        update={"brands": False, "variants": False, "fulfillments": {"physical"}}
    )
    monkeypatch.setattr(
        type(get_settings()), "store", property(lambda _: store.model_copy(update={"commerce": caps}))
    )
    assert not (await search(collection="sale"))["total"]
    assert not (await search(q="آوا"))["total"]
    results = await search()
    assert results["total"] == 1 and not results["facets"]["brands"] and not results["facets"]["options"]
    assert (await client.get("/api/catalog/search?option=size:S")).status_code == 404


async def test_sorting_and_empty_pages(session, search):
    preview = await search(page_size=1, facets=False)
    assert preview["total"] == 2 and len(preview["items"]) == 1
    assert preview["facets"] is None and preview["total_stock"] is None
    assert (await search(sort="price_asc"))["items"][0]["slug"] == "file"
    assert (await search(sort="price_desc"))["items"][0]["slug"] == "coat"
    assert (await search(sort="rating"))["items"][0]["slug"] == "file"
    assert (await search(sort="stock"))["items"][0]["slug"] == "coat"
    session.add(
        Order(
            id="order",
            user_id="user",
            plan_id="digital",
            status="delivered",
            paid_at=utcnow(),
            lines=[
                OrderLine(
                    position=0,
                    plan_id="digital",
                    currency="IRR",
                    amount=900_000,
                    amount_irr=900_000,
                    fulfillment="download",
                    status="delivered",
                )
            ],
        )
    )
    await session.commit()
    assert (await search(sort="popularity"))["items"][0]["slug"] == "file"
    page = await search(page=3, page_size=1)
    assert page["items"] == [] and page["total"] == 2


@pytest.mark.parametrize(
    "params",
    [
        {"page": 0},
        {"page_size": 61},
        {"option": "missing"},
        {"attr": ["a:1"] * 25},
        {"min_price": -1},
        {"q": "word " * 13},
    ],
)
async def test_bounded_query(client, params):
    assert (await client.get("/api/catalog/search", params=params)).status_code == 422
