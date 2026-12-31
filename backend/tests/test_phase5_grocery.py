"""Grocery picking, exact checkout and perishable stock regressions."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.store import load_store
from app.models import Plan, Product, User
from app.models.grocery import GroceryAllocation, GroceryBatch, GroceryRequest
from app.services import grocery, shipping
from tests.test_phase3_zarinpal_cod import IRAN_ADDRESS

ADDRESS_LOCATION = {"province": IRAN_ADDRESS["region"], "city": IRAN_ADDRESS["city"], "postal": IRAN_ADDRESS["postal"]}


@pytest.fixture
async def grocery_shop(client, session, auth_headers, monkeypatch):
    baseline = load_store("retail")
    profile = baseline.model_copy(
        update={"commerce": baseline.commerce.model_copy(update={"industries": frozenset({"grocery"})})},
    )
    monkeypatch.setattr("app.core.config.load_store", lambda _: profile)
    monkeypatch.setattr(get_settings(), "zarinpal_merchant_id", "")
    methods = [
        shipping.ShippingMethodRule(
            id="pickup", name="دریافت حضوری", kind="pickup", carrier_code="pickup", min_order_irr=20_000,
            pickup_address="فروشگاه آزمایشی", provinces=["تهران"], cities=["تهران"],
        ),
        shipping.ShippingMethodRule(
            id="local", name="ارسال محلی", kind="scheduled", base_irr=10_000,
            provinces=["تهران"], cities=["تهران"], min_order_irr=20_000,
            schedule=shipping.ScheduleRule(
                lead_hours=0, same_day_cutoff_hour=0, horizon_days=3, closed_weekdays=[],
                slots=[shipping.TimeSlotRule(id="daily", label="روزانه", start_hour=9, end_hour=23, capacity=1)],
            ),
        ),
    ]
    rules = shipping.Rules(
        demo=True, guest=True, return_days=0, methods=methods,
        zones=[shipping.Zone(id="IR", label="ایران", irr=0, usdt_cents=0, tax_bps=0)],
    )
    monkeypatch.setattr(shipping, "rules", lambda: rules)
    registration = await client.post("/api/auth/register", json={"email": "grocery-staff@example.com", "password": "ShopAdmin123!"})
    assert registration.status_code == 201, registration.text
    staff_headers = {"Authorization": f"Bearer {registration.json()['access_token']}"}
    staff_user = await session.scalar(select(User).where(User.email == "grocery-staff@example.com"))
    staff_user.is_admin = True
    variants = []
    for slug, label, price in (("apple", "سیب", 90_000), ("pear", "گلابی", 100_004)):
        product = Product(slug=slug, name=label, brand="بازار", tagline="خواربار", description="تازه", is_active=True)
        session.add(product)
        await session.flush()
        plan = Plan(
            product_id=product.id, name=label, duration_days=0, price_irr=price,
            price_usdt=0, fulfillment="physical", is_active=True, weight_g=1_000,
        )
        session.add(plan)
        await session.flush()
        variants.append(plan.id)
    await session.commit()
    for plan_id in variants:
        response = await client.put(
            f"/api/admin/grocery/variants/{plan_id}", headers=staff_headers,
            json={"unit": "kg", "minimum": "0.25", "maximum": "6", "increment": "0.25"},
        )
        assert response.status_code == 200, response.text
        for label, days, quantity in [("early", 4, "0.5"), ("late", 12, "3")]:
            response = await client.post(
                "/api/admin/grocery/batches", headers=staff_headers,
                json={"plan_id": plan_id, "label": label, "quantity": quantity,
                      "expires_on": (grocery.today() + timedelta(days=days)).isoformat()},
            )
            assert response.status_code == 201, response.text
    return profile, staff_headers, variants


async def create_pick(client, buyer, staff, requested, picked, *, allow_substitutes=True, actual="1.235"):
    response = await client.post(
        "/api/account/grocery", headers=buyer,
        json={"items": [{"plan_id": requested, "quantity": "1.25"}], "substitutes": allow_substitutes},
    )
    assert response.status_code == 201, response.text
    row = response.json()
    response = await client.put(
        f"/api/admin/grocery/requests/{row['id']}/pick", headers=staff,
        json={"revision": row["revision"], "items": [
            {"requested_plan_id": requested, "plan_id": picked, "quantity": actual},
        ]},
    )
    return row, response


async def test_exact_picked_price_and_refund_use_shared_checkout(client, session, auth_headers, grocery_shop):
    _, staff, (apple, pear) = grocery_shop
    denied = await client.put(
        f"/api/admin/grocery/variants/{pear}", headers=auth_headers,
        json={"unit": "kg", "minimum": "0.25", "maximum": "5", "increment": "0.25"},
    )
    assert denied.status_code == 403
    original, picked = await create_pick(client, auth_headers, staff, apple, pear)
    assert picked.status_code == 200, picked.text
    proposal = picked.json()
    assert proposal["proposal"][0]["amount_irr"] == 123_505
    assert proposal["proposal"][0]["quantity"] == "1.235"
    lot_rows = (await session.execute(
        select(GroceryBatch.label, GroceryAllocation.quantity).join(GroceryAllocation)
        .where(GroceryAllocation.request_id == original["id"]).order_by(GroceryBatch.expires_on)
    )).all()
    assert lot_rows == [("early", 500), ("late", 735)]
    raw = {"items": [{"plan_id": pear, "quantity": 1}], "destination": "IR", "location": ADDRESS_LOCATION}
    assert (await client.post("/api/cart/quote", json=raw)).status_code == 409
    raw["grocery_request"] = original["id"]
    assert (await client.post("/api/cart/quote", json=raw)).status_code == 403
    assert (await client.post("/api/cart/quote", json=raw, headers=auth_headers)).status_code == 409
    stale = await client.post(
        f"/api/account/grocery/{original['id']}/approve", headers=auth_headers, json={"revision": original["revision"]},
    )
    assert stale.status_code == 409
    approved = await client.post(
        f"/api/account/grocery/{original['id']}/approve", headers=auth_headers, json={"revision": proposal["revision"]},
    )
    assert approved.status_code == 200, approved.text
    q = await client.post("/api/cart/quote", json=raw, headers=auth_headers)
    assert q.status_code == 200, q.text
    quote = q.json()
    assert quote["amounts"]["rial"] == 123_505
    assert quote["items"][0]["weight_g"] == 1235
    assert not quote["shipping"]["guest"]
    payment = {
        **raw, "quote_id": quote["quote_id"], "address": IRAN_ADDRESS, "payment_method": "rial",
        "expected_amount": quote["amounts"]["rial"],
    }
    wrong = await client.post(
        "/api/cart/checkout", headers={**auth_headers, "Idempotency-Key": "grocery-amount-mismatch"},
        json={**payment, "expected_amount": 123_504},
    )
    assert wrong.status_code == 409
    order_headers = {**auth_headers, "Idempotency-Key": "grocery-exact-checkout"}
    checkout = await client.post("/api/cart/checkout", headers=order_headers, json=payment)
    assert checkout.status_code == 201, checkout.text
    replay = await client.post("/api/cart/checkout", headers=order_headers, json=payment)
    assert replay.json()["payment"]["id"] == checkout.json()["payment"]["id"]
    order_id = checkout.json()["order"]["id"]
    payment_id = checkout.json()["payment"]["id"]
    callback = await client.get(f"/api/payments/mock/{payment_id}/pay")
    assert callback.status_code == 302, callback.text
    receipt = await client.get(f"/api/orders/{order_id}", headers=auth_headers)
    assert receipt.status_code == 200, receipt.text
    record = receipt.json()
    assert record["status"] == "processing"
    assert record["amount_irr"] == 123_505
    line_id = record["lines"][0]["id"]
    refunded = await client.post(
        f"/api/admin/orders/{order_id}/lines/{line_id}/refund", headers=staff,
        json={"reason": "آزمایش استرداد", "reference": "grocery-refund-fixture"},
    )
    assert refunded.status_code == 200, refunded.text
    assert refunded.json()["refunded_amount"] == 123_505
    remaining = await session.scalars(
        select(GroceryBatch.remaining).where(GroceryBatch.plan_id == pear).order_by(GroceryBatch.expires_on)
    )
    assert list(remaining) == [0, 2265]


async def test_pick_validation_quarantine_and_expiry_release(client, session, auth_headers, grocery_shop):
    _, staff, (apple, pear) = grocery_shop
    wrong_step = await client.post(
        "/api/account/grocery", headers=auth_headers, json={"items": [{"plan_id": apple, "quantity": "1.23"}]},
    )
    assert wrong_step.status_code == 422
    _, rejected = await create_pick(client, auth_headers, staff, apple, pear, allow_substitutes=False)
    assert rejected.status_code == 409
    request, made = await create_pick(client, auth_headers, staff, pear, pear, actual="0.5")
    assert made.status_code == 200, made.text
    lot = await session.scalar(select(GroceryBatch).where(GroceryBatch.plan_id == pear, GroceryBatch.label == "early"))
    assert lot.remaining == 0
    quarantined = await client.post(f"/api/admin/grocery/batches/{lot.id}/quarantine", headers=staff)
    assert quarantined.status_code == 200, quarantined.text
    response = await client.post(
        f"/api/account/grocery/{request['id']}/approve", headers=auth_headers, json={"revision": made.json()["revision"]},
    )
    assert response.status_code == 409
    saved = await session.get(GroceryRequest, request["id"])
    saved.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await session.commit()
    assert await grocery.expire_requests(session) == 1
    await session.refresh(lot)
    assert lot.remaining == 500 and lot.quarantined
    assert (await grocery.variant_stock(session, [pear]))[pear] == 12


async def test_delivery_slot_and_packing_workflow(client, session, auth_headers, grocery_shop):
    _, staff, (apple, _) = grocery_shop
    request, picked = await create_pick(client, auth_headers, staff, apple, apple, actual="0.625")
    assert picked.status_code == 200, picked.text
    approved = await client.post(
        f"/api/account/grocery/{request['id']}/approve", headers=auth_headers, json={"revision": picked.json()["revision"]},
    )
    assert approved.status_code == 200, approved.text
    basket = {
        "items": [{"plan_id": apple, "quantity": 1}], "grocery_request": request["id"], "destination": "IR",
        "location": ADDRESS_LOCATION, "shipping_method": "local",
    }
    q = await client.post("/api/cart/quote", json=basket, headers=auth_headers)
    assert q.status_code == 200, q.text
    by_id = {m["id"]: m for m in q.json()["shipping"]["groups"]["default"]["eligible_methods"]}
    slot = next(s for s in by_id["local"]["available_slots"] if s["available"])
    assert slot["date"] > grocery.today().isoformat()
    no_slot = await client.post(
        "/api/cart/checkout", headers={**auth_headers, "Idempotency-Key": "grocery-missing-slot"},
        json={**basket, "address": IRAN_ADDRESS, "payment_method": "rial",
              "expected_amount": q.json()["amounts"]["rial"], "quote_id": q.json()["quote_id"]},
    )
    assert no_slot.status_code == 409
    basket["shipping_selection"] = {"default": {"method_id": "local", "slot_id": slot["slot_id"], "slot_date": slot["date"]}}
    quote = (await client.post("/api/cart/quote", json=basket, headers=auth_headers)).json()
    checkout = await client.post(
        "/api/cart/checkout", headers={**auth_headers, "Idempotency-Key": "grocery-selected-slot"},
        json={**basket, "address": IRAN_ADDRESS, "payment_method": "rial",
              "expected_amount": quote["amounts"]["rial"], "quote_id": quote["quote_id"]},
    )
    assert checkout.status_code == 201, checkout.text
    order_id = checkout.json()["order"]["id"]
    payment_id = checkout.json()["payment"]["id"]
    assert (await client.get(f"/api/payments/mock/{payment_id}/pay")).status_code == 302
    endpoint = f"/api/admin/grocery/requests/{request['id']}/fulfill"
    revision = (await session.get(GroceryRequest, request["id"])).revision
    for action, extra in (("pack", {}), ("ship", {"courier": "پیک فروشگاه", "tracking": "TEST-123"}), ("deliver", {})):
        stage = await client.post(endpoint, headers=staff, json={"action": action, "revision": revision, **extra})
        assert stage.status_code == 200, stage.text
        revision = stage.json()["revision"]
    order = await client.get(f"/api/orders/{order_id}", headers=auth_headers)
    assert order.json()["status"] == "delivered"
    assert order.json()["lines"][0]["tracking"] == "TEST-123"


async def test_grocery_gate_and_catalog_stock(client, auth_headers, grocery_shop, monkeypatch):
    profile, _, (apple, _) = grocery_shop
    path = "/api/catalog/search?available=true&q=apple"
    available = await client.get(path)
    assert available.status_code == 200, available.text
    assert available.json()["total"] == 1
    available = await client.get("/api/catalog/search?available=true")
    assert available.status_code == 200, available.text
    assert available.json()["total"] == 2
    assert available.json()["total_stock"] == 28
    assert all(product["plans"][0]["grocery"] for product in available.json()["items"])
    disabled = profile.model_copy(update={"commerce": profile.commerce.model_copy(update={"industries": frozenset()})})
    monkeypatch.setattr("app.core.config.load_store", lambda _: disabled)
    assert (await client.get("/api/account/grocery", headers=auth_headers)).status_code == 404
    response = await client.get("/api/catalog/search?available=true")
    assert response.json()["total"] == 0
    assert (await client.post("/api/cart/quote", json={"items": [{"plan_id": apple, "quantity": 1}]})).status_code == 409

async def test_grocery_cod_uses_confirmed_amount_and_requires_packing(client, session, auth_headers, grocery_shop):
    _, staff, (apple, _) = grocery_shop
    values = (await client.get("/api/admin/merchant/settings", headers=staff)).json()["values"]
    values["cod"].update(enabled=True, require_verified_phone=False, fee_irr=8_000)
    settings = await client.put("/api/admin/merchant/settings", json=values, headers=staff)
    assert settings.status_code == 200, settings.text
    request, proposal = await create_pick(client, auth_headers, staff, apple, apple, actual="1.625")
    assert proposal.status_code == 200, proposal.text
    approved = await client.post(
        f"/api/account/grocery/{request['id']}/approve", headers=auth_headers,
        json={"revision": proposal.json()["revision"]},
    )
    assert approved.status_code == 200, approved.text
    basket = {
        "items": [{"plan_id": apple, "quantity": 1}], "grocery_request": request["id"],
        "destination": "IR", "location": ADDRESS_LOCATION, "shipping_method": "pickup",
    }
    quoted = await client.post("/api/cart/quote", json=basket, headers=auth_headers)
    assert quoted.status_code == 200, quoted.text
    quote = quoted.json()
    assert quote["amounts"]["cod"] == 154_250
    checkout = await client.post(
        "/api/cart/checkout", headers={**auth_headers, "Idempotency-Key": "grocery-cod-accepted"},
        json={**basket, "address": IRAN_ADDRESS, "payment_method": "cod",
              "expected_amount": quote["amounts"]["cod"], "quote_id": quote["quote_id"]},
    )
    assert checkout.status_code == 201, checkout.text
    assert checkout.json()["payment"]["status"] == "cod_pending"
    order_id = checkout.json()["order"]["id"]
    settlement = {"action": "collect_and_deliver", "reference": "GROCERY-COD-POS-1"}
    cod_url = f"/api/admin/operations/cod/{order_id}"
    assert (await client.post(cod_url, headers=staff, json=settlement)).status_code == 409
    fulfill_url = f"/api/admin/grocery/requests/{request['id']}/fulfill"
    revision = (await session.get(GroceryRequest, request["id"])).revision
    pack = await client.post(fulfill_url, headers=staff, json={"action": "pack", "revision": revision})
    assert pack.status_code == 200, pack.text
    ship = await client.post(
        fulfill_url, headers=staff,
        json={"action": "ship", "revision": pack.json()["revision"], "courier": "دریافت حضوری", "tracking": "COD-123"},
    )
    assert ship.status_code == 200, ship.text
    collected = await client.post(cod_url, headers=staff, json=settlement)
    assert collected.status_code == 200, collected.text
    assert collected.json()["payment_status"] == "paid"
    receipt = await client.get(f"/api/orders/{order_id}", headers=auth_headers)
    assert receipt.json()["status"] == "delivered"
    assert receipt.json()["amount_irr"] == 154_250
