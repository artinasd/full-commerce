"""Exercise write paths against real API auth, transactions and public discovery."""

import pytest
import pytest_asyncio
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import get_settings
from app.core.store import Commerce
from app.models import User
from app.schemas.commerce import AttributeIn, canonical_value

ADMIN = "/api/admin/catalog"


@pytest_asyncio.fixture
async def staff(client, auth_headers, session):
    assert (await client.get(ADMIN, headers=auth_headers)).status_code == 403
    buyer = await session.scalar(select(User).where(User.email == "buyer@example.com"))
    buyer.is_admin = True
    await session.commit()
    client.headers.update(auth_headers)
    return client


async def save(client, section, slug, **data):
    res = await client.put(ADMIN + "/" + section, json={"slug": slug, "name": slug, **data})
    assert res.status_code == 200, res.text
    return res.json()["id"]


async def test_tree_cache_reassignment_and_visibility(staff, catalog):
    nav = "/api/catalog/navigation"
    original = await staff.get(nav, headers={"X-Request-ID": "catalog-check-123"})
    assert original.headers["X-Request-ID"] == "catalog-check-123"
    assert not original.json()["categories"]
    a = await save(staff, "categories", "parent")
    b = await save(staff, "categories", "child", parent_id=a)
    c = await save(staff, "categories", "other")
    assert len((await staff.get(nav)).json()["categories"]) == 3
    assert (
        await staff.put(ADMIN + "/categories", json=dict(slug="parent", id=a, name="p", parent_id=b))
    ).status_code == 409
    await save(staff, "categories", "parent", id=a, is_active=False)
    assert [r["id"] for r in (await staff.get(nav)).json()["categories"]] == [c]
    data = dict(category_ids=[a, c])
    assert (await staff.put(ADMIN + "/products/" + catalog["product_id"], json=data)).status_code == 200
    path = ADMIN + "/categories/" + a
    assert (await staff.delete(path)).status_code == 409
    assert (await staff.delete(path + "?reassign=" + b)).status_code == 409
    assert (await staff.delete(path + "?reassign=" + c)).status_code == 200
    assert (await staff.get("/api/products/" + catalog["slug"])).json()["category_ids"] == [c]
    assert next(r for r in (await staff.get(nav)).json()["categories"] if r["id"] == b)["parent_id"] == c


async def test_assign_required_template_and_collections(staff, catalog):
    attr = await save(staff, "attributes", "fabric", kind="multi", choices=["silk", "linen"])
    cat = await save(staff, "categories", "shirts", template={attr: True})
    brand = await save(staff, "brands", "atelier")
    manual = await save(staff, "collections", "picks")
    auto = await save(
        staff, "collections", "summer", rules=dict(category="shirts", brand="atelier", available=True)
    )
    path = ADMIN + "/products/" + catalog["product_id"]
    assignment = dict(category_ids=[cat], brand_id=brand, collection_ids=[manual])
    for values in ([], ["bad"]):
        res = await staff.put(path, json={**assignment, "specifications": {attr: values}})
        assert res.status_code == 422
    assert (await staff.get("/api/products/" + catalog["slug"])).json()["category_ids"] == []
    assignment["specifications"] = {attr: ["silk", "linen"]}
    assert (await staff.put(path, json=assignment)).status_code == 200
    assert (await staff.put(path, json={"collection_ids": [auto]})).status_code == 422
    for slug in ("picks", "summer"):
        found = (await staff.get("/api/catalog/search?collection=" + slug)).json()
        assert found["total"] == 1
        assert found["items"][0]["specifications"][0]["values"] == ["linen", "silk"]
    assert (await staff.delete(ADMIN + "/brands/" + brand)).status_code == 409
    assert (await staff.delete(ADMIN + "/categories/" + cat)).status_code == 409
    assert (await staff.delete(ADMIN + "/attributes/" + attr)).status_code == 409
    await save(staff, "categories", "shirts", id=cat, template={attr: True})
    new = await save(staff, "attributes", "pages", kind="number")
    assert (
        await staff.put(
            ADMIN + "/categories", json=dict(id=cat, name="shirts", slug="shirts", template={new: True})
        )
    ).status_code == 409


async def test_bulk_variants_are_atomic_and_cost_is_private(staff, catalog):
    pid = catalog["product_id"]
    path = ADMIN + "/products/" + pid
    base = dict(
        product_id=pid,
        name="linen",
        fulfillment="physical",
        price_irr=4_000_000_000,
        cost_irr=23,
        weight_g=89,
        dimensions_mm=[1, 2, 3],
        swatches={"color": "#ffffff"},
    )
    rows = [
        dict(**base, sku="SKU-" + v, barcode=v, options={"size": v, "color": "white"}) for v in ("S", "M")
    ]

    async def put(items):
        return await staff.put(path + "/variants", json=dict(rows=items))

    assert (await put([rows[0], rows[0]])).status_code == 409
    assert (await put([dict(rows[0], photo_ids=["foreign-id"])])).status_code == 422
    assert (await put([rows[0], dict(rows[1], barcode="S")])).status_code == 409
    res = await put(rows)
    assert res.status_code == 200, res.text
    ids = res.json()["ids"]
    assert (await staff.get(path)).json()["costs"][ids[0]] == 23
    assert (await put([dict(rows[0], id=ids[0], price_irr=4300000000)])).status_code == 200
    result = await staff.get("/api/catalog/search?option=size:S&option=color:white")
    assert "cost_irr" not in result.text
    assert result.json()["items"][0]["plans"][0]["price_irr"] == 4300000000
    assert (await put([dict(rows[0], id=ids[0], fulfillment="account")])).status_code == 409
    assert (await put([rows[0]] * 251)).status_code == 422


async def test_disabled_fulfillment_and_modules(staff, catalog, monkeypatch):
    cfg = get_settings()
    monkeypatch.setattr(cfg, "store_profile", "retail")
    monkeypatch.setattr(type(cfg), "store", property(lambda _: profile))
    from app.core.store import load_store

    profile = load_store("retail").model_copy(
        update=dict(
            commerce=Commerce(
                brands=False, categories=False, variants=False, attributes=False, fulfillments=["physical"]
            )
        )
    )
    product_path = "/api/products/" + catalog["slug"]
    assert (await staff.get(product_path)).status_code == 404
    assert (await staff.get(product_path + "/reviews")).status_code == 404
    assert (await staff.post(product_path + "/stock-alert", json={})).status_code == 404
    assert (await staff.get("/api/catalog/plans/" + catalog["plan_id"])).status_code == 404
    assert (
        await staff.post("/api/cart/quote", json={"items": [{"plan_id": catalog["plan_id"], "quantity": 1}]})
    ).status_code == 409
    assert (await staff.put(ADMIN + "/brands", json={"name": "Test", "slug": "test"})).status_code == 404
    assert (await staff.get("/api/catalog/search?category=a")).status_code == 404
    assert (await staff.get("/api/catalog/search?option=size:S")).status_code == 404
    assert (await staff.get("/api/catalog/search?attr=color:x")).status_code == 404


@pytest.mark.parametrize(
    "kind,value,expected",
    [
        ("text", "نام", "نام"),
        ("boolean", "false", "false"),
        ("number", "۴٢٫۵۰۰", "42.5"),
        ("measurement", "12.050", "12.05"),
        ("date", "2028-02-29", "2028-02-29"),
        ("color", "#AAbbCC", "#aabbcc"),
    ],
)
def test_spec_values(kind, value, expected):
    a = AttributeIn(name="spec", kind=kind, slug="spec", unit="g")
    assert canonical_value(a, value) == expected


@pytest.mark.parametrize(
    "kwargs",
    [
        {"variants": 1},
        {"max_cart_units": True},
        {"max_cart_units": 1001},
        {"fulfillments": []},
        {"unexpected": False},
    ],
)
def test_typed_capabilities(kwargs):
    with pytest.raises(ValidationError):
        Commerce(**kwargs)


async def test_public_plan_lookup_obeys_availability(client, catalog, session):
    from app.models import Plan

    path = "/api/catalog/plans/" + catalog["plan_id"]
    response = await client.get(path)
    assert response.json()["id"] == catalog["plan_id"]
    assert "cost_irr" not in response.json()
    plan = await session.get(Plan, catalog["plan_id"])
    plan.is_active = False
    await session.commit()
    assert (await client.get(path)).status_code == 404


async def test_navigation_survives_cache_outage(staff, monkeypatch):
    from types import SimpleNamespace

    from redis.exceptions import ConnectionError

    async def offline(*args, **kwargs):
        raise ConnectionError("Offline")

    # Simulate cache failure during navigation, after the auth revocation check.
    monkeypatch.setattr("app.services.merchandising.cache", SimpleNamespace(get=offline, set=offline))
    await save(staff, "categories", "present")
    assert (await staff.get("/api/catalog/navigation")).json()["categories"][0]["slug"] == "present"


async def test_jobs_skip_disabled_accounts_and_continue_after_failure(monkeypatch, session_factory):
    from app.core.store import load_store
    from app.services import worker

    retail = load_store("retail")
    monkeypatch.setattr("app.core.config.load_store", lambda _: retail)
    assert await worker.orders.renew_reminders(None) == 0
    assert await worker.orders.process_auto_renewals(None) == 0
    calls = []

    async def fail(session):
        calls.append(session)
        raise RuntimeError("Expiry failed")

    async def later(session):
        calls.append(session)
        return 0

    monkeypatch.setattr(worker, "get_session_factory", lambda: session_factory)
    monkeypatch.setattr(worker.orders, "release_expired", fail)
    monkeypatch.setattr(worker.notifications, "process_pending", later)
    with pytest.raises(ExceptionGroup, match="Background jobs failed"):
        await worker._work()
    assert len(calls) == 2 and calls[0] is not calls[1]
