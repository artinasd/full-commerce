"""Contract tests for Phase 3 Iranian locations, postal verification, address book, and shipping engine."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models import Category, InventoryItem, MerchantConfig, Plan, Product, ProductCategory, User
from app.services import locations, postal_verification, shipping


async def _set_merchant_settings(session, **overrides) -> None:
    store = get_settings().store
    row = await session.get(MerchantConfig, store.id)
    base = {
        "name": store.name,
        "contact": store.contact,
        "logo": store.logo,
        "accent": store.accent,
    }
    if row is None:
        row = MerchantConfig(profile=store.id, revision=1, settings={**base, **overrides})
        session.add(row)
    else:
        row.revision += 1
        row.settings = {**row.settings, **overrides}
    await session.commit()


async def _create_physical_product(
    session,
    *,
    slug: str,
    name: str,
    sku: str,
    price_irr: int,
    weight_g: int = 500,
    dimensions_mm: list[int] | None = None,
    category_ids: list[str] | None = None,
    stock: int = 5,
) -> tuple[Product, Plan]:
    product = Product(
        slug=slug,
        name=name,
        brand="TestBrand",
        tagline="physical item",
        description="physical test item",
        features=["durable"],
        accent="#0284c7",
    )
    session.add(product)
    await session.flush()
    for cid in category_ids or []:
        session.add(ProductCategory(product_id=product.id, category_id=cid))
    plan = Plan(
        product_id=product.id,
        name="استاندارد",
        sku=sku,
        fulfillment="physical",
        price_irr=price_irr,
        price_usdt=10,
        weight_g=weight_g,
        dimensions_mm=dimensions_mm,
    )
    session.add(plan)
    await session.flush()
    for _ in range(stock):
        session.add(
            InventoryItem(plan_id=plan.id, encrypted_payload="stock", status="available")
        )
    await session.commit()
    return product, plan


def _iran_address(**overrides) -> dict:
    base = {
        "label": "منزل",
        "name": "سارا رضایی",
        "email": "buyer@example.com",
        "phone": "09123456789",
        "country": "IR",
        "region": "تهران",
        "city": "تهران",
        "street": "خیابان آزادی، کوچه مهر",
        "building_number": "24",
        "unit": "5",
        "floor": "3",
        "postal": "1998714351",
        "delivery_instructions": "زنگ واحد ۵ را بزنید",
    }
    return {**base, **overrides}


def _baseline_rules(methods: list[shipping.ShippingMethodRule] | None = None, **kwargs) -> shipping.Rules:
    return shipping.Rules(
        demo=False,
        guest=True,
        return_days=7,
        zones=[shipping.Zone(id="IR", label="سراسر ایران", irr=100_000, usdt_cents=200, tax_bps=0)],
        methods=methods or [],
        **kwargs,
    )


async def _fund_buyer(session, email: str = "buyer@example.com", balance: int = 50_000_000) -> User:
    user = await session.scalar(select(User).where(User.email == email))
    assert user is not None
    user.wallet_balance = balance
    await session.commit()
    return user


# ── Locations & Postal Verification ───────────────────────────────────


async def test_iran_locations_dataset_counts_and_provinces(client):
    resp = await client.get("/api/locations/iran")
    assert resp.status_code == 200
    assert "max-age=3600" in resp.headers.get("Cache-Control", "")
    data = resp.json()
    provinces = data["provinces"]
    assert len(provinces) == 31
    total_cities = sum(len(p["cities"]) for p in provinces)
    assert total_cities >= 400

    p_resp = await client.get("/api/locations/iran/provinces")
    assert p_resp.status_code == 200
    plist = p_resp.json()
    assert len(plist) == 31
    assert sum(p["city_count"] for p in plist) == total_cities


async def test_iran_locations_search_normalization(client):
    # Arabic yeh & kaf match Persian names
    r_shiraz = await client.get("/api/locations/iran/search", params={"q": "شيراز"})
    assert r_shiraz.status_code == 200
    assert any(item["name_fa"] == "شیراز" and item["province_code"] == "IR-07" for item in r_shiraz.json()["items"])

    r_karaj = await client.get("/api/locations/iran/search", params={"q": "كرج"})
    assert r_karaj.status_code == 200
    assert any(item["name_fa"] == "کرج" and item["province_code"] == "IR-30" for item in r_karaj.json()["items"])

    # Persian digit normalization in province code lookup
    r_code = await client.get("/api/locations/iran/search", params={"q": "IR-۲۳"})
    assert r_code.status_code == 200
    assert any(item["kind"] == "province" and item["province_code"] == "IR-23" for item in r_code.json()["items"])

    # Tashkil stripped
    r_yazd = await client.get("/api/locations/iran/search", params={"q": "يَزد"})
    assert r_yazd.status_code == 200
    assert any(item["name_fa"] == "یزد" for item in r_yazd.json()["items"])

    # Province filter scopes results and limit is honored
    r_scoped = await client.get(
        "/api/locations/iran/search", params={"q": "ا", "province": "IR-10", "limit": 5}
    )
    assert r_scoped.status_code == 200
    items = r_scoped.json()["items"]
    assert 0 < len(items) <= 5
    assert all(i["kind"] == "city" and i["province_code"] == "IR-10" for i in items)


def test_validate_iran_province_city():
    prov, city = locations.validate_iran_province_city("تهران", "تهران")
    assert prov["code"] == "IR-23" and city["name_fa"] == "تهران"

    prov2, city2 = locations.validate_iran_province_city("IR-07", "شيراز")
    assert prov2["name_fa"] == "فارس" and city2["name_fa"] == "شیراز"

    prov3, city3 = locations.validate_iran_province_city("Isfahan", "kashan")
    assert prov3["code"] == "IR-10" and city3["name_fa"] == "کاشان"

    with pytest.raises(ValueError):
        locations.validate_iran_province_city("تهران", "شیراز")
    with pytest.raises(ValueError):
        locations.validate_iran_province_city("استان نامعتبر", "تهران")
    with pytest.raises(ValueError):
        locations.validate_iran_province_city("تهران", "شهر ناموجود")


async def test_postal_verify_format_only_vs_fixture_and_gnaf_unavailable(client, session):
    try:
        # 1) Invalid format
        r_bad = await client.post("/api/locations/postal/verify", json={"postal": "1234567890"})
        assert r_bad.status_code == 200
        assert r_bad.json()["format_valid"] is False
        assert r_bad.json()["verification_status"] == "mismatch"
        assert r_bad.json()["authoritative"] is False

        # 2) Valid format, disabled adapter -> format_only, authoritative=False
        r_fmt = await client.post(
            "/api/locations/postal/verify",
            json={"postal": "۱۹۹۸۷-۱۴۳۵۱", "province": "تهران", "city": "تهران"},
        )
        assert r_fmt.status_code == 200
        assert r_fmt.json()["postal"] == "1998714351"
        assert r_fmt.json()["format_valid"] is True
        assert r_fmt.json()["verification_status"] == "format_only"
        assert r_fmt.json()["authoritative"] is False

        # 3) PO box rejected by default, allowed when merchant enables allow_po_box_postal
        r_po_reject = await client.post("/api/locations/postal/verify", json={"postal": "1998514351"})
        assert r_po_reject.json()["format_valid"] is False
        await _set_merchant_settings(session, address_rules={"allow_po_box_postal": True})
        r_po_ok = await client.post("/api/locations/postal/verify", json={"postal": "1998514351"})
        assert r_po_ok.json()["format_valid"] is True
        assert r_po_ok.json()["verification_status"] == "format_only"

        # 4) FixturePostalAdapter -> verified & mismatch
        fixture_adapter = postal_verification.FixturePostalAdapter(
            {
                "1998714351": {
                    "province": "تهران",
                    "city": "تهران",
                    "street": "بلوار نلسون ماندلا",
                    "building_number": "12",
                }
            }
        )
        postal_verification.set_adapter_override(fixture_adapter)

        r_ver = await client.post(
            "/api/locations/postal/verify",
            json={"postal": "1998714351", "province": "تهران", "city": "تهران"},
        )
        assert r_ver.status_code == 200
        assert r_ver.json()["verification_status"] == "verified"
        assert r_ver.json()["authoritative"] is True
        assert r_ver.json()["suggested"]["city"] == "تهران"

        r_mm_city = await client.post(
            "/api/locations/postal/verify",
            json={"postal": "1998714351", "province": "فارس", "city": "شیراز"},
        )
        assert r_mm_city.status_code == 200
        assert r_mm_city.json()["verification_status"] == "mismatch"
        assert r_mm_city.json()["authoritative"] is True

        r_mm_missing = await client.post(
            "/api/locations/postal/verify",
            json={"postal": "7134711111", "province": "فارس", "city": "شیراز"},
        )
        assert r_mm_missing.status_code == 200
        assert r_mm_missing.json()["verification_status"] == "mismatch"
        assert r_mm_missing.json()["authoritative"] is True

        # 5) IranPostGnafAdapter with httpx.MockTransport returning 503 -> unavailable
        def unavailable_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(503, json={"error": "upstream down"})

        gnaf_adapter = postal_verification.IranPostGnafAdapter(
            "https://gnaf.example.test/verify",
            "test-gnaf-key",
            transport=httpx.MockTransport(unavailable_handler),
        )
        postal_verification.set_adapter_override(gnaf_adapter)

        r_unavail = await client.post(
            "/api/locations/postal/verify",
            json={"postal": "1998714351", "province": "تهران", "city": "تهران"},
        )
        assert r_unavail.status_code == 200
        assert r_unavail.json()["verification_status"] == "unavailable"
        assert r_unavail.json()["authoritative"] is False
    finally:
        postal_verification.set_adapter_override(None)


# ── Address Book CRUD ─────────────────────────────────────────────────


async def test_address_book_crud_and_iranian_fields(client, auth_headers):
    # Add first address -> default
    r1 = await client.post("/api/account/addresses", headers=auth_headers, json=_iran_address())
    assert r1.status_code == 200, r1.text
    items = r1.json()
    assert len(items) == 1
    first_id = items[0]["id"]
    assert items[0]["is_default"] is True
    assert items[0]["address"]["building_number"] == "24"
    assert items[0]["address"]["unit"] == "5"
    assert items[0]["address"]["floor"] == "3"
    assert items[0]["address"]["delivery_instructions"] == "زنگ واحد ۵ را بزنید"
    assert items[0]["address"]["phone"] == "09123456789"
    assert items[0]["address"]["province_code"] == "IR-23"

    # Add second address -> not default
    r2 = await client.post(
        "/api/account/addresses",
        headers=auth_headers,
        json=_iran_address(
            label="محل کار",
            region="فارس",
            city="شیراز",
            street="بلوار کریم‌خان زند",
            building_number="88",
            unit="12",
            postal="7134711111",
            delivery_instructions="تحویل به نگهبانی",
        ),
    )
    assert r2.status_code == 200, r2.text
    items = r2.json()
    assert len(items) == 2
    second_id = items[1]["id"]
    assert items[0]["is_default"] is True
    assert items[1]["is_default"] is False

    # Edit first address preserving plaque/unit/instructions and id
    r_edit = await client.put(
        f"/api/account/addresses/{first_id}",
        headers=auth_headers,
        json=_iran_address(
            building_number="26",
            unit="9",
            delivery_instructions="تماس قبل از ارسال",
        ),
    )
    assert r_edit.status_code == 200, r_edit.text
    edited = next(i for i in r_edit.json() if i["id"] == first_id)
    assert edited["address"]["building_number"] == "26"
    assert edited["address"]["unit"] == "9"
    assert edited["address"]["delivery_instructions"] == "تماس قبل از ارسال"

    # Set second address as default
    r_def = await client.post(f"/api/account/addresses/{second_id}/default", headers=auth_headers)
    assert r_def.status_code == 200, r_def.text
    flags = {i["id"]: i["is_default"] for i in r_def.json()}
    assert flags == {first_id: False, second_id: True}

    # Delete current default -> remaining address is promoted to default
    r_del = await client.delete(f"/api/account/addresses/{second_id}", headers=auth_headers)
    assert r_del.status_code == 200, r_del.text
    remaining = r_del.json()
    assert len(remaining) == 1
    assert remaining[0]["id"] == first_id
    assert remaining[0]["is_default"] is True

    # Verify persisted via GET
    r_list = await client.get("/api/account/addresses", headers=auth_headers)
    assert r_list.status_code == 200
    assert r_list.json()[0]["address"]["building_number"] == "26"
    assert r_list.json()[0]["address"]["delivery_instructions"] == "تماس قبل از ارسال"

    # Delete unknown id -> 404
    assert (await client.delete("/api/account/addresses/nonexistent", headers=auth_headers)).status_code == 404


# ── Advanced Shipping Engine ──────────────────────────────────────────


async def test_shipping_location_overrides_specificity(client, session, monkeypatch):
    _, plan = await _create_physical_product(
        session, slug="ov-item", name="Override Item", sku="OV-1", price_irr=1_000_000
    )
    method = shipping.ShippingMethodRule(
        id="std",
        name="پست عادی",
        pricing_mode="flat",
        base_irr=200_000,
        location_overrides=[
            shipping.LocationRateOverride(province="تهران", base_irr=100_000, estimate_min_days=2, estimate_max_days=3),
            shipping.LocationRateOverride(city="تهران", base_irr=70_000, estimate_min_days=1, estimate_max_days=2),
            shipping.LocationRateOverride(postal_prefix="199", base_irr=40_000, estimate_min_days=0, estimate_max_days=1),
        ],
    )
    monkeypatch.setattr(shipping, "rules", lambda: _baseline_rules([method]))

    async def fee_for(province: str, city: str, postal: str) -> int:
        r = await client.post(
            "/api/cart/quote",
            json={
                "items": [{"plan_id": plan.id, "quantity": 1}],
                "destination": "IR",
                "location": {"province": province, "city": city, "postal": postal},
            },
        )
        assert r.status_code == 200, r.text
        return r.json()["shipping"]["fees"]["rial"]

    # Base rate (different province)
    assert await fee_for("فارس", "شیراز", "7134711111") == 200_000
    # Province override (Tehran province, non-Tehran city)
    assert await fee_for("تهران", "شهریار", "3351611111") == 100_000
    # City override (Tehran city, other postal prefix)
    assert await fee_for("تهران", "تهران", "1411711111") == 70_000
    # Postal prefix override (most specific)
    assert await fee_for("تهران", "تهران", "1998714351") == 40_000


async def test_shipping_pricing_modes_and_free_over_threshold(client, session, monkeypatch):
    # Weight item: 1200g each; 2 units = 2400g
    _, w_plan = await _create_physical_product(
        session, slug="w-item", name="Weight Item", sku="W-1", price_irr=300_000, weight_g=1200
    )
    # Volumetric item: 400x300x200 mm -> 24_000_000 / 6000 = 4000g volumetric vs 500g actual
    _, v_plan = await _create_physical_product(
        session,
        slug="v-item",
        name="Volumetric Item",
        sku="V-1",
        price_irr=400_000,
        weight_g=500,
        dimensions_mm=[400, 300, 200],
    )
    methods = [
        shipping.ShippingMethodRule(id="m_flat", name="ثابت", pricing_mode="flat", base_irr=80_000),
        shipping.ShippingMethodRule(
            id="m_weight",
            name="وزنی",
            pricing_mode="weight",
            base_irr=50_000,
            included_weight_g=1000,
            weight_step_g=500,
            per_weight_step_irr=20_000,
        ),
        shipping.ShippingMethodRule(
            id="m_vol",
            name="حجمی",
            pricing_mode="volumetric",
            base_irr=60_000,
            included_weight_g=1000,
            weight_step_g=1000,
            per_weight_step_irr=25_000,
        ),
        shipping.ShippingMethodRule(
            id="m_qty",
            name="تعدادی",
            pricing_mode="quantity",
            base_irr=40_000,
            included_units=1,
            per_unit_irr=15_000,
        ),
        shipping.ShippingMethodRule(
            id="m_val",
            name="ارزش سفارش",
            pricing_mode="order_value",
            value_tiers=[
                shipping.ValueTier(min_irr=0, max_irr=500_000, fee_irr=70_000, fee_bps=0),
                shipping.ValueTier(min_irr=500_001, max_irr=None, fee_irr=10_000, fee_bps=500),
            ],
        ),
        shipping.ShippingMethodRule(
            id="m_free",
            name="ارسال رایگان",
            pricing_mode="flat",
            base_irr=90_000,
            free_over_irr=500_000,
        ),
    ]
    monkeypatch.setattr(shipping, "rules", lambda: _baseline_rules(methods, volumetric_divisor=6000))

    async def quote_method(plan_id: str, qty: int, method_id: str) -> dict:
        r = await client.post(
            "/api/cart/quote",
            json={
                "items": [{"plan_id": plan_id, "quantity": qty}],
                "destination": "IR",
                "shipping_method": method_id,
            },
        )
        assert r.status_code == 200, r.text
        return r.json()["shipping"]["groups"]["default"]

    # Flat: 80,000
    assert (await quote_method(w_plan.id, 1, "m_flat"))["fee_irr"] == 80_000
    # Weight: 2 * 1200g = 2400g -> extra 1400g -> ceil(1400/500) = 3 steps -> 50k + 60k = 110k
    wq = await quote_method(w_plan.id, 2, "m_weight")
    assert wq["actual_weight_g"] == 2400 and wq["billed_weight_g"] == 2400 and wq["fee_irr"] == 110_000
    # Volumetric: 4000g -> extra 3000g -> 3 steps * 25k + 60k = 135k
    vq = await quote_method(v_plan.id, 1, "m_vol")
    assert vq["actual_weight_g"] == 500 and vq["billed_weight_g"] == 4000 and vq["fee_irr"] == 135_000
    # Quantity: 3 units -> 2 extra * 15k + 40k = 70k
    assert (await quote_method(w_plan.id, 3, "m_qty"))["fee_irr"] == 70_000
    # Order value tiers: 300k -> 70k; 600k -> 10k + 5% (30k) = 40k
    assert (await quote_method(w_plan.id, 1, "m_val"))["fee_irr"] == 70_000
    assert (await quote_method(w_plan.id, 2, "m_val"))["fee_irr"] == 40_000
    # Free-over threshold: 300k -> 90k (not free); 600k -> 0 (free)
    f_below = await quote_method(w_plan.id, 1, "m_free")
    assert f_below["fee_irr"] == 90_000 and f_below["is_free"] is False
    f_above = await quote_method(w_plan.id, 2, "m_free")
    assert f_above["fee_irr"] == 0 and f_above["is_free"] is True


async def test_shipping_product_and_category_subtree_restrictions(client, session, monkeypatch):
    parent = Category(slug="electronics", name="الکترونیک")
    session.add(parent)
    await session.flush()
    child = Category(slug="laptops", name="لپ‌تاپ", parent_id=parent.id)
    other = Category(slug="books", name="کتاب")
    session.add_all([child, other])
    await session.commit()

    laptop_prod, laptop_plan = await _create_physical_product(
        session, slug="laptop-1", name="Laptop", sku="LAP-1", price_irr=1_000_000, category_ids=[child.id]
    )
    book_prod, book_plan = await _create_physical_product(
        session, slug="book-1", name="Book", sku="BK-1", price_irr=200_000, category_ids=[other.id]
    )

    methods = [
        shipping.ShippingMethodRule(id="general", name="پست عمومی", base_irr=50_000),
        shipping.ShippingMethodRule(
            id="elec_only",
            name="پیک بیمه الکترونیک",
            base_irr=120_000,
            allowed_category_ids=[parent.id],
        ),
        shipping.ShippingMethodRule(
            id="book_only",
            name="پست کتاب",
            base_irr=30_000,
            allowed_product_ids=[book_prod.id],
        ),
    ]
    monkeypatch.setattr(shipping, "rules", lambda: _baseline_rules(methods))

    # Child category product qualifies for parent category method
    r_lap = await client.post(
        "/api/cart/quote",
        json={
            "items": [{"plan_id": laptop_plan.id, "quantity": 1}],
            "destination": "IR",
            "shipping_method": "elec_only",
        },
    )
    assert r_lap.status_code == 200, r_lap.text
    assert r_lap.json()["shipping"]["method_id"] == "elec_only"

    # Book does NOT qualify for electronics-only method
    r_book_bad = await client.post(
        "/api/cart/quote",
        json={
            "items": [{"plan_id": book_plan.id, "quantity": 1}],
            "destination": "IR",
            "shipping_method": "elec_only",
        },
    )
    assert r_book_bad.status_code == 422

    # Book qualifies for product-restricted method; laptop does not
    assert (
        await client.post(
            "/api/cart/quote",
            json={
                "items": [{"plan_id": book_plan.id, "quantity": 1}],
                "destination": "IR",
                "shipping_method": "book_only",
            },
        )
    ).status_code == 200
    assert (
        await client.post(
            "/api/cart/quote",
            json={
                "items": [{"plan_id": laptop_plan.id, "quantity": 1}],
                "destination": "IR",
                "shipping_method": "book_only",
            },
        )
    ).status_code == 422
    assert laptop_prod.id != book_prod.id


async def test_shipping_local_pickup_zero_fee(client, session, auth_headers, monkeypatch):
    await _fund_buyer(session)
    _, plan = await _create_physical_product(
        session, slug="pickup-item", name="Pickup Item", sku="PK-1", price_irr=400_000
    )
    method = shipping.ShippingMethodRule(
        id="pickup",
        name="تحویل حضوری",
        kind="pickup",
        carrier_code="pickup",
        base_irr=99_000,  # Ignored for pickup
        pickup_address="تهران، خیابان شریعتی، پلاک ۱۰",
        pickup_hours="شنبه تا چهارشنبه ۹ تا ۱۸",
    )
    monkeypatch.setattr(shipping, "rules", lambda: _baseline_rules([method]))

    q = (
        await client.post(
            "/api/cart/quote",
            json={"items": [{"plan_id": plan.id, "quantity": 1}], "destination": "IR", "shipping_method": "pickup"},
        )
    ).json()
    grp = q["shipping"]["groups"]["default"]
    assert grp["fee_irr"] == 0
    assert grp["is_free"] is True
    assert grp["pickup_address"] == "تهران، خیابان شریعتی، پلاک ۱۰"
    assert grp["pickup_hours"] == "شنبه تا چهارشنبه ۹ تا ۱۸"
    assert q["amounts"]["wallet"] == 400_000


async def test_scheduled_delivery_jalali_slots_and_capacity(client, session, auth_headers, monkeypatch):
    await _fund_buyer(session)
    _, plan = await _create_physical_product(
        session, slug="sched-item", name="Scheduled Item", sku="SC-1", price_irr=500_000, stock=5
    )
    method = shipping.ShippingMethodRule(
        id="scheduled",
        name="ارسال زمان‌بندی‌شده",
        kind="scheduled",
        base_irr=60_000,
        schedule=shipping.ScheduleRule(
            lead_hours=0,
            horizon_days=5,
            closed_weekdays=[4],
            slots=[
                shipping.TimeSlotRule(
                    id="morning",
                    label="۹ تا ۱۲",
                    start_hour=9,
                    end_hour=12,
                    capacity=1,
                    surcharge_irr=15_000,
                )
            ],
        ),
    )
    monkeypatch.setattr(shipping, "rules", lambda: _baseline_rules([method]))

    # Quote lists available Jalali-labeled slots
    q1 = (
        await client.post(
            "/api/cart/quote",
            json={
                "items": [{"plan_id": plan.id, "quantity": 1}],
                "destination": "IR",
                "shipping_method": "scheduled",
            },
        )
    ).json()
    slots = q1["shipping"]["groups"]["default"]["eligible_methods"][0]["available_slots"]
    assert len(slots) >= 1
    chosen_slot = next(s for s in slots if s["available"])
    assert chosen_slot["remaining"] == 1
    assert chosen_slot["jalali_date"]
    assert "۹ تا ۱۲" in chosen_slot["label"]

    # Quote with chosen slot adds surcharge
    sel = {"default": {"method_id": "scheduled", "slot_date": chosen_slot["date"], "slot_id": chosen_slot["slot_id"]}}
    q_sel = (
        await client.post(
            "/api/cart/quote",
            json={
                "items": [{"plan_id": plan.id, "quantity": 1}],
                "destination": "IR",
                "shipping_selection": sel,
            },
        )
    ).json()
    assert q_sel["shipping"]["groups"]["default"]["fee_irr"] == 75_000
    assert q_sel["shipping"]["groups"]["default"]["slot_label"] == chosen_slot["label"]

    # Checkout consumes the single slot capacity
    r_co = await client.post(
        "/api/cart/checkout",
        headers={**auth_headers, "Idempotency-Key": "sched-order-1"},
        json={
            "items": [{"plan_id": plan.id, "quantity": 1}],
            "destination": "IR",
            "shipping_selection": sel,
            "payment_method": "wallet",
            "expected_amount": q_sel["amounts"]["wallet"],
            "quote_id": q_sel["quote_id"],
            "address": _iran_address(),
        },
    )
    assert r_co.status_code == 201, r_co.text

    # Re-quoting now marks that exact slot full (remaining=0, available=False)
    r_full = await client.post(
        "/api/cart/quote",
        json={
            "items": [{"plan_id": plan.id, "quantity": 1}],
            "destination": "IR",
            "shipping_selection": sel,
        },
    )
    assert r_full.status_code == 409

    q_after = (
        await client.post(
            "/api/cart/quote",
            json={
                "items": [{"plan_id": plan.id, "quantity": 1}],
                "destination": "IR",
                "shipping_method": "scheduled",
            },
        )
    ).json()
    slots_after = q_after["shipping"]["groups"]["default"]["eligible_methods"][0]["available_slots"]
    matched = next(s for s in slots_after if s["date"] == chosen_slot["date"] and s["slot_id"] == chosen_slot["slot_id"])
    assert matched["remaining"] == 0
    assert matched["available"] is False


async def test_multiple_shipment_groups_exact_freight_allocation(client, session, auth_headers, monkeypatch):
    await _fund_buyer(session)
    _, light_plan = await _create_physical_product(
        session, slug="light-item", name="Light Item", sku="LT-1", price_irr=200_000
    )
    heavy_prod, heavy_plan = await _create_physical_product(
        session, slug="heavy-item", name="Heavy Item", sku="HV-1", price_irr=800_000
    )

    methods = [
        shipping.ShippingMethodRule(id="std_default", name="پست عادی", group="default", base_irr=45_000),
        shipping.ShippingMethodRule(
            id="heavy_freight",
            name="باربری سنگین",
            group="heavy",
            base_irr=180_000,
            allowed_product_ids=[heavy_prod.id],
        ),
    ]
    monkeypatch.setattr(shipping, "rules", lambda: _baseline_rules(methods))

    items = [
        {"plan_id": light_plan.id, "quantity": 2},
        {"plan_id": heavy_plan.id, "quantity": 1},
    ]
    q = (await client.post("/api/cart/quote", json={"items": items, "destination": "IR"})).json()
    groups = q["shipping"]["groups"]
    assert set(groups.keys()) == {"default", "heavy"}
    assert groups["default"]["fee_irr"] == 45_000
    assert groups["heavy"]["fee_irr"] == 180_000
    assert q["shipping"]["fees"]["wallet"] == 225_000

    r_co = await client.post(
        "/api/cart/checkout",
        headers={**auth_headers, "Idempotency-Key": "multi-group-1"},
        json={
            "items": items,
            "destination": "IR",
            "payment_method": "wallet",
            "expected_amount": q["amounts"]["wallet"],
            "quote_id": q["quote_id"],
            "address": _iran_address(),
        },
    )
    assert r_co.status_code == 201, r_co.text
    order = r_co.json()["order"]
    assert order["amount_irr"] == 2 * 200_000 + 800_000 + 45_000 + 180_000

    # Verify exact per-group freight allocation on persisted OrderLines
    from app.models import Order as OrderModel

    db_order = await session.get(OrderModel, order["id"])
    default_lines = [line for line in db_order.lines if line.shipment_group == "default"]
    heavy_lines = [line for line in db_order.lines if line.shipment_group == "heavy"]
    assert len(default_lines) == 2 and sum(line.freight for line in default_lines) == 45_000
    assert len(heavy_lines) == 1 and sum(line.freight for line in heavy_lines) == 180_000


async def test_historical_shipping_snapshot_preserved_after_rules_change(client, session, auth_headers, monkeypatch):
    await _fund_buyer(session)
    _, plan = await _create_physical_product(
        session, slug="snap-item", name="Snapshot Item", sku="SN-1", price_irr=300_000
    )
    v1_rules = _baseline_rules(
        [shipping.ShippingMethodRule(id="express_v1", name="پیک سریع نسخه ۱", base_irr=65_000, estimate_min_days=1, estimate_max_days=2)]
    )
    monkeypatch.setattr(shipping, "rules", lambda: v1_rules)
    await _set_merchant_settings(session, shipping=v1_rules.model_dump())

    q = (
        await client.post(
            "/api/cart/quote", json={"items": [{"plan_id": plan.id, "quantity": 1}], "destination": "IR"}
        )
    ).json()
    r_co = await client.post(
        "/api/cart/checkout",
        headers={**auth_headers, "Idempotency-Key": "snap-order-1"},
        json={
            "items": [{"plan_id": plan.id, "quantity": 1}],
            "destination": "IR",
            "payment_method": "wallet",
            "expected_amount": q["amounts"]["wallet"],
            "quote_id": q["quote_id"],
            "address": _iran_address(),
        },
    )
    assert r_co.status_code == 201, r_co.text
    order_id = r_co.json()["order"]["id"]

    # Merchant completely changes shipping rules afterward
    v2_rules = _baseline_rules(
        [shipping.ShippingMethodRule(id="express_v2", name="ارسال جدید گران‌تر", base_irr=250_000, estimate_min_days=4, estimate_max_days=6)]
    )
    await _set_merchant_settings(session, shipping=v2_rules.model_dump())

    # New quotes reflect v2
    q_v2 = (
        await client.post(
            "/api/cart/quote", json={"items": [{"plan_id": plan.id, "quantity": 1}], "destination": "IR"}
        )
    ).json()
    assert q_v2["shipping"]["method_id"] == "express_v2"
    assert q_v2["shipping"]["fees"]["wallet"] == 250_000

    # Historical order snapshot remains frozen at v1
    r_order = await client.get(f"/api/orders/{order_id}", headers=auth_headers)
    assert r_order.status_code == 200
    snap = r_order.json()["shipment"]["shipping_snapshot"]
    assert snap["groups"]["default"]["method_id"] == "express_v1"
    assert snap["groups"]["default"]["method_name"] == "پیک سریع نسخه ۱"
    assert snap["groups"]["default"]["fee_irr"] == 65_000
    assert r_order.json()["shipment"]["shipping_method_id"] == "express_v1"
    assert r_order.json()["amount_irr"] == 365_000
