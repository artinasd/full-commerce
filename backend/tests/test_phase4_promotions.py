"""Cart campaigns use exact snapshots, quotas, checkout intents and returns."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import Order, User
from app.models.models import CheckoutRequest
from app.services import campaigns
from tests import test_shipping

ADDRESS = test_shipping.ADDRESS
goods = test_shipping.goods


async def make_campaign(client, admin, name, rules, **options):
    response = await client.post("/api/admin/promotions", headers=admin, json={
        "title": name, "enabled": True, "rules": rules, **options,
    })
    assert response.status_code == 201, response.text
    return response.json()


async def quote(client, items, *, code=None, headers=None):
    payload = {"items": items, "destination": "US-CA", "coupon": code}
    result = await client.post("/api/cart/quote", json=payload, headers=headers)
    assert result.status_code == 200, result.text
    return payload, result.json()


async def test_exact_promotion_tax_refund_and_persistent_cart(client, auth_headers, session, catalog, goods):
    admin, physical = goods
    buyer = await session.scalar(select(User).where(User.email == ADDRESS["email"]))
    buyer.tags = ["vip"]
    await session.commit()
    denied = await client.get("/api/admin/promotions", headers=auth_headers)
    assert denied.status_code == 403
    coupon = await make_campaign(client, admin, "Fixed offer", {
        "kind": "fixed", "value": 3, "stackable": True, "customer_limit": 1,
        "targets": {"variants": [physical["plan_id"]]}, "first_purchase": True, "segments": ["vip"],
    }, code="unit_3", ends_at=(datetime.now(UTC) + timedelta(days=1)).isoformat())
    await make_campaign(client, admin, "Delivery offer", {"kind": "free_shipping", "stackable": True})

    digital = {"plan_id": catalog["plan_id"], "quantity": 1}
    items = [physical, digital]
    token = str(uuid4())
    put = await client.put("/api/account/cart", headers=auth_headers, json={
        "revision": 0, "items": items, "saved": [digital], "merge_token": token,
    })
    assert put.status_code == 200, put.text
    assert put.json()["revision"] == 1
    fetched = await client.get("/api/account/cart", headers=auth_headers)
    assert fetched.json() == put.json()
    duplicate_merge = await client.put("/api/account/cart", headers=auth_headers, json={
        "revision": 0, "items": items, "saved": [digital], "merge_token": token,
    })
    assert duplicate_merge.json() == fetched.json()
    assert (await client.put("/api/account/cart", headers=auth_headers, json={
        "revision": 0, "items": [], "saved": [],
    })).status_code == 409

    _, guest_quote = await quote(client, items, code="unit_3")
    assert guest_quote["coupon_status"] == "ineligible"
    payload, buyer_quote = await quote(client, items, code="unit_3", headers=auth_headers)
    assert buyer_quote["coupon_status"] == "applied"
    assert buyer_quote["discounts"] == {"merchandise_irr": 3, "freight_irr": 101}
    assert buyer_quote["items"][0]["net_irr"] == [200_008, 200_009]
    assert buyer_quote["shipping"]["taxes"]["wallet"] == 20_000
    assert buyer_quote["amounts"]["wallet"] == 1_110_017

    body = {**payload, "cart_revision": fetched.json()["revision"], "quote_id": buyer_quote["quote_id"],
            "address": ADDRESS, "customer_note": "Please contact me before dispatch.",
            "payment_method": "wallet", "expected_amount": buyer_quote["amounts"]["wallet"]}
    headers = {**auth_headers, "Idempotency-Key": "campaign-checkout"}
    response = await client.post("/api/cart/checkout", headers=headers, json=body)
    assert response.status_code == 201, response.text
    order = response.json()["order"]
    assert order["discount_irr"] == 3
    assert order["customer_note"] == body["customer_note"]
    persisted = await session.get(Order, order["id"])
    assert body["customer_note"] not in persisted.encrypted_customer_note
    fingerprint = await session.scalar(select(CheckoutRequest).where(CheckoutRequest.key == "campaign-checkout"))
    assert "customer_note_fingerprint" in fingerprint.request and "customer_note" not in fingerprint.request
    assert response.json()["payment"]["amount"] == sum(line["amount"] for line in order["lines"])
    replay = await client.post("/api/cart/checkout", headers=headers, json=body)
    assert replay.json()["order"]["id"] == order["id"]
    assert (await client.post("/api/cart/checkout", headers={**headers, "Idempotency-Key": "different-intent"},
                              json=body)).status_code == 409
    stored = (await client.get("/api/account/cart", headers=auth_headers)).json()
    assert not stored["items"] and stored["saved"][0]["plan_id"] == digital["plan_id"]

    first = order["lines"][0]
    result = await client.post(f"/api/admin/orders/{order['id']}/lines/{first['id']}/refund", headers=admin,
                               json={"reason": "Fixture return"})
    assert result.status_code == 200, result.text
    assert result.json()["refunded_amount"] == 210_008
    result = await client.get("/api/admin/promotions/report", headers=admin)
    assert result.status_code == 200, result.text
    report = {row["id"]: row for row in result.json()["items"]}
    assert report[coupon["id"]]["orders"] == "1"
    assert report[coupon["id"]]["reversed_merchandise_irr"] == "2"
    free = next(row for row in report.values() if row["title"] == "Delivery offer")
    assert free["freight_irr"] == "101" and free["reversed_freight_irr"] == "51"
    _, again = await quote(client, items, code="unit_3", headers=auth_headers)
    assert again["coupon_status"] == "ineligible"


async def test_global_reservation_limit_releases_on_cancellation(client, auth_headers, goods):
    admin, physical = goods
    created = await make_campaign(client, admin, "Limited", {
        "kind": "percentage", "value": 1000, "global_limit": 1,
    })
    original, offered = await quote(client, [physical])
    assert offered["promotions"][0]["id"] == created["id"]
    body = {**original, "payment_method": "rial", "expected_amount": offered["amounts"]["rial"],
            "quote_id": offered["quote_id"], "address": ADDRESS}
    response = await client.post("/api/cart/checkout", headers={**auth_headers, "Idempotency-Key": "limit-order"}, json=body)
    assert response.status_code == 201, response.text
    one_item = {**physical, "quantity": 1}
    _, unavailable = await quote(client, [one_item])
    assert not unavailable["promotions"]
    order_id = response.json()["order"]["id"]
    assert (await client.post(f"/api/orders/{order_id}/cancel", headers=auth_headers)).status_code == 200
    _, released = await quote(client, [physical])
    assert released["promotions"] == offered["promotions"]


async def test_complimentary_cart_does_not_open_gateway(client, auth_headers, goods, catalog, monkeypatch):
    admin, _ = goods
    await make_campaign(client, admin, "Complimentary", {"kind": "percentage", "value": 10_000})
    item = {"plan_id": catalog["plan_id"], "quantity": 1}
    payload = {"items": [item]}
    quote_response = await client.post("/api/cart/quote", headers=auth_headers, json=payload)
    assert quote_response.status_code == 200, quote_response.text
    quoted = quote_response.json()
    assert quoted["amounts"] == {"free": 0}

    async def must_not_call_gateway(*args, **kwargs):
        pytest.fail("A complimentary checkout must not open a gateway payment")

    monkeypatch.setattr("app.services.payments.create_payment", must_not_call_gateway)
    response = await client.post("/api/cart/checkout", headers={**auth_headers, "Idempotency-Key":"complimentary"},
                                 json={**payload,"payment_method":"free","expected_amount":0,"quote_id":quoted["quote_id"]})
    assert response.status_code == 201, response.text
    order, payment = (response.json()[key] for key in ("order", "payment"))
    assert order["status"] == "delivered" and order["amount_irr"] == 0
    assert payment["amount"] == 0 and payment["gateway"] == "free" and payment["status"] == "paid"
    result = await client.post(f"/api/admin/orders/{order['id']}/lines/{order['lines'][0]['id']}/refund", headers=admin,
                               json={"reason": "Fixture return"})
    assert result.status_code == 200 and result.json()["refunded_amount"] == 0


@pytest.mark.parametrize(("rules", "expected"), [
    ({"kind": "buy_x_get_y", "buy_get": {"buy_quantity": 1, "reward_quantity": 1, "reward_variants": ["gift"]}},
     {1: 80, 2: 20}),
    ({"kind": "bundle", "bundle": {"variants": {"trigger": 1, "gift": 1}, "price_irr": 321}}, {1: 143, 2: 36}),
])
def test_linked_offer_allocates_partial_return_fairly(rules, expected):
    one = campaigns.Unit(1, "trigger", "prod", "physical", 400, 400)
    two = campaigns.Unit(2, "gift", "gift", "physical", 100, 100)
    offer = campaigns.Rules.model_validate(rules)
    assert campaigns._discount(offer, [one, two], [one, two]) == expected
