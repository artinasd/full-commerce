"""Install isolated starter profiles and exercise the shared purchase lifecycle for each."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app import cli
from app.core.config import get_settings
from app.core.security import create_access_token
from app.core.store import load_store
from app.industry_presets import SOURCE, materialize, presets
from app.models import InventoryItem, Product, User
from app.models.baskets import CustomerCart
from app.services import industry, inventory

ADDRESS = {"name": "آزمایش خریدار", "country": "IR", "region": "تهران", "city": "تهران",
           "street": "خیابان نمونه پلاک ۲", "postal": "1557312345", "phone": "09121234567", "email": "buyer@example.com"}
LOCATION = {"province": ADDRESS["region"], "city": ADDRESS["city"], "postal": ADDRESS["postal"]}


async def success(response, code=200):
    assert response.status_code == code, response.text
    return response.json()


async def rate_furniture(client, buyer, staff, plan, payload):
    rate = await success(await client.post("/api/account/industry/delivery-quotes", headers=buyer, json={
        "plan_id": plan.id, "zone": "IR", **LOCATION, "notes": "طبقه اول",
    }), 201)
    rate_id = rate["id"]
    await success(await client.put(f"/api/admin/industry/delivery-quotes/{rate_id}", headers=staff, json={
        "fee_irr": 2_500_001, "method_id": "bulky", "valid_hours": 24,
    }))
    response = await client.post("/api/cart/quote", headers=buyer, json=payload)
    assert response.status_code == 409
    payload["delivery_quote"] = rate_id


async def pick_grocery(client, buyer, staff, plan, payload):
    request = await success(await client.post("/api/account/grocery", headers=buyer, json={
        "items": [{"plan_id": plan.id, "quantity": "0.75"}],
    }), 201)
    key = request["id"]
    proposed = await success(await client.put(f"/api/admin/grocery/requests/{key}/pick", headers=staff, json={
        "revision": request["revision"],
        "items": [{"requested_plan_id": plan.id, "plan_id": plan.id, "quantity": "0.815"}],
    }))
    await success(await client.post(f"/api/account/grocery/{key}/approve", headers=buyer, json={"revision": proposed["revision"]}))
    payload["grocery_request"] = key
    payload["shipping_method"] = "local-pickup"
    return key


@pytest.mark.parametrize("preset", presets())
async def test_starter_setup_and_paid_order(preset, client, session, session_factory, auth_headers, tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("STORE_PHOTOS_DIRECTORY", str(SOURCE.parent / "public" / "stores"))
    output = materialize(preset, "industry-test")
    assert output.name == "industry-test"
    with pytest.raises(FileExistsError):
        materialize(preset, "industry-test")
    load_store.cache_clear()
    store = load_store("industry-test")
    load_store.cache_clear()
    monkeypatch.setattr("app.core.config.load_store", lambda _: store)
    monkeypatch.setattr(cli, "get_session_factory", lambda: session_factory)
    settings = get_settings()
    monkeypatch.setattr(settings, "digital_local_root", str(tmp_path / "private-files"))
    monkeypatch.setattr(settings, "digital_stage_root", str(tmp_path / "private-staging"))
    monkeypatch.setattr(settings, "zarinpal_merchant_id", "")

    async def already_created():
        pass

    monkeypatch.setattr(cli, "_ensure_tables", already_created)
    await cli.seed()
    count = len((await session.scalars(select(Product))).all())
    await cli.seed()
    assert len((await session.scalars(select(Product))).all()) == count
    staff = User(is_admin=True, email="industry-staff@example.com", referral_code="INDUSTRY-STAFF")
    session.add(staff)
    await session.commit()
    admin = {"Authorization": f"Bearer {create_access_token(staff.id)}"}

    fixture = presets()[preset]["catalog"][0]
    product = await session.scalar(select(Product).where(Product.slug == fixture["slug"]))
    plan = product.plans[0]
    search = await success(await client.get("/api/catalog/search", params={"q": product.name, "available": "true"}))
    assert [row["id"] for row in search["items"]] == [product.id]
    if preset == "books":
        result = await success(await client.get("/api/catalog/search", params={"q": "9786000001018", "attr": "language:فارسی"}))
        assert [row["id"] for row in result["items"]] == [product.id]
    if fixture.get("industry_details"):
        path = f"/api/admin/industry/products/{product.id}"
        details = await success(await client.get(path, headers=admin))
        assert (await client.put(path, headers=auth_headers, json=details)).status_code == 403
        await success(await client.put(path, headers=admin, json=details))
        public = await success(await client.get(f"/api/industry/products/{product.id}"))
        assert public["industry"] == details["industry"]
    else:
        assert (await client.get(f"/api/admin/industry/products/{product.id}", headers=admin)).status_code == 404

    payload = {"items": [{"plan_id": plan.id, "quantity": 1}]}
    if plan.fulfillment == "physical":
        payload.update(destination="IR", location=LOCATION)
    surcharge = 0
    if preset == "handmade":
        payload["items"][0]["customizations"] = {"glaze": "indigo", "gift-note": "هدیه برای مینا"}
        surcharge = 350_000
    if preset == "jewelry":
        payload["items"][0]["customizations"] = {"engraving": "بهار"}
        surcharge = 900_000
    if preset == "furniture":
        await rate_furniture(client, auth_headers, admin, plan, payload)
    grocery_id = await pick_grocery(client, auth_headers, admin, plan, payload) if preset == "grocery" else None
    if preset == "cosmetics":
        session.add(InventoryItem(plan_id=plan.id, status="available", batch_code="expired", encrypted_payload="unused",
                                  expires_on=industry.today() - timedelta(days=1)))
        await session.commit()
        assert await inventory.available_count(session, plan.id) == 16
        assert (await client.post("/api/admin/industry/stock", headers=admin, json={
            "plan_id": plan.id, "batch_code": "bad", "expires_on": "2020-12-30",
        })).status_code == 422

    quote = await success(await client.post("/api/cart/quote", headers=auth_headers, json=payload))
    if not grocery_id:
        assert quote["subtotal_irr"] == plan.price_irr + surcharge
    else:
        assert quote["subtotal_irr"] == 1_206_200
    if preset == "furniture":
        assert quote["shipping"]["fees"]["rial"] == 2_500_001
    payment_body = {**payload, "payment_method": "rial", "expected_amount": quote["amounts"]["rial"],
                    "quote_id": quote["quote_id"]}
    if preset == "handmade":
        persisted = await success(await client.put("/api/account/cart", headers=auth_headers, json={
            "revision": 0, "items": payload["items"], "saved": [],
        }))
        assert persisted["items"][0]["customizations"] == payload["items"][0]["customizations"]
        saved = await session.scalar(select(CustomerCart))
        assert "customizations" not in saved.items[0] and saved.items[0]["sealed_customizations"]
        payment_body["cart_revision"] = persisted["revision"]
    if plan.fulfillment == "physical":
        payment_body["address"] = ADDRESS
    created = await success(await client.post("/api/cart/checkout", headers={**auth_headers, "Idempotency-Key": "phase-five-starter"},
                                              json=payment_body), 201)
    settlement = await client.get(f"/api/payments/mock/{created['payment']['id']}/pay")
    assert settlement.status_code == 302, settlement.text
    url = f"/api/orders/{created['order']['id']}"
    order = await success(await client.get(url, headers=auth_headers))
    line = order["lines"][0]
    assert line["status"] == ("processing" if plan.fulfillment == "physical" else "delivered")
    line_id = line["id"]
    if plan.fulfillment == "physical" and not grocery_id:
        receipt = (await success(await client.get(url+"/industry-details", headers=auth_headers))).get(line_id, {})
        if preset == "cosmetics":
            assert receipt["batch_code"] == "HYD-410"
        if preset in {"electronics", "mobile-accessories"}:
            assert receipt["serial_number"] and receipt["warranty"]["days"] == 365
        if preset in {"handmade", "jewelry", "furniture"}:
            assert receipt["production_status"] == "queued"
            ship_path = f"/api/admin/orders/{order['id']}/lines/{line_id}/shipping"
            assert (await client.post(ship_path, headers=admin, json={"action": "ship", "carrier": "پیک", "tracking": "1001"})).status_code == 409
            endpoint = f"/api/admin/industry/production/{order['id']}/{line_id}"
            for stage in ("producing", "ready"):
                await success(await client.put(endpoint, headers=admin, json={"status": stage}))
    if plan.fulfillment == "account":
        assert (await success(await client.get(f"{url}/lines/{line_id}/access", headers=auth_headers)))["email"]
        assert (await client.get(f"{url}/lines/{line_id}/otp", headers=auth_headers)).status_code == 200
    if plan.fulfillment == "license":
        assert (await success(await client.get(f"{url}/lines/{line_id}/access", headers=auth_headers)))["license_key"].startswith("DEMO-")
    if preset == "downloads":
        assert (await client.get(f"{url}/lines/{line_id}/access", headers=auth_headers)).status_code == 200
    if preset == "online-courses":
        assert len(await success(await client.get("/api/account/courses", headers=auth_headers))) == 1

    refunded = await success(await client.post(f"/api/admin/orders/{order['id']}/lines/{line_id}/refund", headers=admin,
                                               json={"method": "manual_bank", "reference": "test-settlement", "reason": "Fixture refund"}))
    assert refunded["status"] == "refunded"
    if plan.fulfillment != "physical" and preset != "online-courses":
        assert (await client.get(f"{url}/lines/{line_id}/access", headers=auth_headers)).status_code in {403, 404, 409}
