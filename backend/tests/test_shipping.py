from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models.models import CheckoutRequest, InventoryItem, Notification, Order, Shipment, User
from app.services import shipping

ADDRESS = dict(name="Test Buyer", phone="+14155550111", postal="94103", email="buyer@example.com",
               street="42 Example Road", city="Example City")
GUEST = {"Idempotency-Key": "guest-order", "X-Guest-Token": "d" * 64}


@pytest.fixture
async def goods(client, session, catalog, auth_headers, monkeypatch):
    rules = shipping.Rules(demo=False, guest=True, return_days=14, zones=[
        shipping.Zone(id="US-CA", label="Example", irr=101, usdt_cents=51, tax_bps=500),
    ])
    monkeypatch.setattr(shipping, "rules", lambda: rules)
    result = await client.post("/api/auth/register", json={"email": "staff@example.com", "password": "ShopAdmin123"})
    admin = {"Authorization": "Bearer " + result.json()["access_token"]}
    staff = await session.scalar(select(User).where(User.email == "staff@example.com"))
    staff.is_admin = True
    buyer = await session.scalar(select(User).where(User.email == ADDRESS["email"]))
    buyer.wallet_balance = 5_000_000
    await session.commit()
    plan = await client.post("/api/admin/plans", headers=admin, json={
        "name": "Book", "product_id": catalog["product_id"], "sku": "ITEM-1",
        "fulfillment": "physical", "price_irr": 200010, "price_usdt": "4.50",
    })
    assert plan.status_code == 201, plan.text
    plan_id = plan.json()["id"]
    result = await client.post("/api/admin/inventory", headers=admin, json={"plan_id": plan_id, "items": [{}, {}, {}]})
    assert result.status_code == 201, result.text
    return admin, {"plan_id": plan_id, "quantity": 2}


async def intent(client, items, method="rial"):
    data = {"items": items, "destination": "US-CA"}
    response = await client.post("/api/cart/quote", json=data)
    assert response.status_code == 200, response.text
    quote = response.json()
    return dict(**data, payment_method=method, expected_amount=quote["amounts"][method],
                quote_id=quote["quote_id"], address=ADDRESS)


async def test_shipping_requires_destination_and_fresh_quote(client, goods, auth_headers, monkeypatch):
    _, item = goods
    quote = (await client.post("/api/cart/quote", json={"items": [item]})).json()
    assert quote["shipping"]["guest"] and quote["amounts"] == {}
    invalid = await client.post("/api/cart/quote", json={"items": [item], "destination": "US-NY"})
    assert invalid.status_code == 422
    body = await intent(client, [item])
    assert body["expected_amount"] == 2 * (200010 + 10001) + 101
    for changes, status in [({"address": None}, 422), ({"expected_amount": 400020}, 409),
                            ({"quote_id": quote["quote_id"]}, 409), ({"address": {"name": "A"}}, 422)]:
        result = await client.post("/api/cart/checkout", headers={**auth_headers, "Idempotency-Key": "order-test"}, json={**body, **changes})
        assert result.status_code == status, result.text
    shipping.rules().guest = False
    result = await client.post("/api/cart/guest", headers=GUEST, json=await intent(client, [item]))
    assert result.status_code == 403
    monkeypatch.setattr(shipping, "rules", lambda: None)
    assert (await client.post("/api/cart/quote", json={"items": [item]})).status_code == 409


async def test_guest_private_replay_and_cancel(client, goods, auth_headers, session):
    _, item = goods
    body = await intent(client, [item], "crypto")
    assert body["expected_amount"] == 2 * (450 + 23) + 51
    result = await client.post("/api/cart/guest", headers=GUEST, json=body)
    assert result.status_code == 201, result.text
    order = result.json()["order"]
    assert order["shipment"]["guest"] and order["shipment"]["address"]["region"] == "CA"
    assert GUEST["X-Guest-Token"] not in result.text
    shipment = await session.get(Shipment, order["id"])
    assert ADDRESS["street"] not in str(shipment.encrypted_details)
    assert ADDRESS["street"] not in str((await session.scalar(select(CheckoutRequest))).request)
    notice = await session.scalar(select(Notification).where(Notification.kind == "shipping_update"))
    assert notice.email is None and "sealed" in notice.payload
    assert (await client.post("/api/cart/guest", headers=GUEST, json=body)).json()["order"]["id"] == order["id"]
    conflict = await client.post("/api/cart/guest", headers=GUEST, json={**body, "address": {**ADDRESS, "postal": "00000"}})
    assert conflict.status_code == 409
    path = "/api/orders/" + order["id"]
    for target in [path, path + "/invoice", "/api/payments/" + result.json()["payment"]["id"]]:
        assert (await client.get(target, headers={"X-Guest-Token": "b" * 64})).status_code == 401
        assert (await client.get(target, headers=auth_headers)).status_code == 404
        assert (await client.get(target, headers=GUEST)).status_code == 200
    assert (await client.post(path + "/cancel", headers=GUEST)).status_code == 200
    assert (await client.post("/api/cart/guest", headers={**GUEST, "Idempotency-Key": "second-key"}, json=body)).status_code == 409
    saved = await session.get(Order, order["id"])
    saved.created_at = datetime.now(UTC) - timedelta(days=181)
    await session.commit()
    assert (await client.get(path, headers=GUEST)).status_code == 401
    assert (await client.post("/api/cart/guest", headers=GUEST, json=body)).status_code == 401


async def test_mixed_fulfillment_refunds_and_return_deadline(client, session, goods, auth_headers, catalog):
    admin, item = goods
    items = [item, {"plan_id": catalog["plan_id"], "quantity": 1}]
    assert (await client.post("/api/cart/guest", headers=GUEST, json=await intent(client, items))).status_code == 403
    body = await intent(client, items, "wallet")
    assert (await client.post("/api/cart/guest", headers=GUEST, json=body)).status_code == 403
    result = await client.post("/api/cart/checkout", headers={**auth_headers, "Idempotency-Key": "order-test"}, json=body)
    assert result.status_code == 201, result.text
    order = result.json()["order"]
    assert order["status"] == "processing"
    one, two, digital = order["lines"]
    assert digital["status"] == "delivered" and digital["tax"] == 0
    assert [one["freight"], two["freight"]] == [51, 50]
    assert sum(line["amount"] for line in order["lines"]) == body["expected_amount"] == order["amount_irr"]
    path = "/orders/" + order["id"] + "/lines/"
    assert (await client.get("/api" + path + digital["id"] + "/access", headers=auth_headers)).status_code == 200

    async def move(line, action, code=200, **details):
        res = await client.post("/api/admin" + path + line["id"] + "/shipping", headers=admin,
                                json={"action": action, **details})
        assert res.status_code == code, res.text
        return res.json()

    async def refund(line, code=200):
        res = await client.post("/api/admin" + path + line["id"] + "/refund", headers=admin,
                                json={"reason": "Refund test"})
        assert res.status_code == code, res.text

    await move(digital, "deliver", 404)
    await move(one, "deliver", 409)
    await move(one, "ship", 422)
    assert (await move(one, "ship", carrier="Test", tracking="123"))["status"] == "partially_shipped"
    await move(one, "ship", 409, carrier="Test", tracking="123")
    await refund(one, 409)
    await refund(two)
    await refund(two)
    await move(two, "ship", 409)
    await move(one, "deliver")
    url = "/api" + path + one["id"]
    assert (await client.get(url + "/access", headers=auth_headers)).status_code == 404
    reason = {"reason": "Wrong size"}
    assert (await client.post(url + "/return", headers=admin, json=reason)).status_code == 404
    saved = await session.get(Order, order["id"])
    line = next(row for row in saved.lines if row.id == one["id"])
    line.delivered_at = datetime.now(UTC) - timedelta(days=15)
    await session.commit()
    assert (await client.post(url + "/return", headers=auth_headers, json=reason)).status_code == 409
    line.delivered_at = datetime.now(UTC)
    await session.commit()
    assert (await client.post(url + "/return", headers=auth_headers, json=reason)).status_code == 200
    assert (await client.post(url + "/return", headers=auth_headers, json=reason)).status_code == 409
    await move(one, "receive", 409)
    await move(one, "approve", reply="Return by post")
    await refund(one, 409)
    await move(one, "receive", restock=True)
    await move(one, "receive", 409)
    await refund(one)
    await refund(one)
    assert (await session.get(InventoryItem, line.inventory_item_id)).status == "available"
    buyer = await session.scalar(select(User).where(User.email == ADDRESS["email"]))
    assert buyer.wallet_balance == 5_000_000 - digital["amount"]


def test_demo_policy_is_disabled_in_production():
    path = get_settings().store.directory / "shipping.json"
    assert shipping.load_rules(path, False) is not None
    assert shipping.load_rules(path, True) is None
    with pytest.raises(ValueError):
        shipping.Rules.model_validate({"demo": False, "guest": True, "return_days": 10, "zones": [
            dict(id=code, label="overlap", irr=1, usdt_cents=1, tax_bps=0) for code in ("US", "US-CA")
        ]})


async def test_declined_return_and_non_resalable_unit(client, goods, auth_headers, session):
    admin, item = goods
    body = await intent(client, [item], "wallet")
    purchase = await client.post("/api/cart/checkout", headers={**auth_headers, "Idempotency-Key": "return-123"}, json=body)
    order = purchase.json()["order"]
    reason = {"reason": "Damaged in transit"}
    for i, line in enumerate(order["lines"]):
        path = "/orders/" + order["id"] + "/lines/" + line["id"]
        url = "/api/admin" + path + "/shipping"
        dispatch = dict(action="ship", carrier="Test", tracking="TRACK-1")
        assert (await client.post(url, headers=auth_headers, json=dispatch)).status_code == 403
        assert (await client.post(url, headers=admin, json=dispatch)).status_code == 200
        assert (await client.post(url, headers=admin, json={"action": "deliver"})).status_code == 200
        assert (await client.post("/api" + path + "/return", headers=auth_headers, json=reason)).status_code == 200
        decision = "approve" if i else "decline"
        assert (await client.post(url, headers=admin, json={"action": decision})).status_code == 422
        result = await client.post(url, headers=admin, json={"action": decision, "reply": "Contact support"})
        assert result.status_code == 200
        received = await client.post(url, headers=admin, json={"action": "receive"})
        assert received.status_code == (200 if i else 409)
        refund = await client.post("/api/admin" + path + "/refund", headers=admin, json=reason)
        assert refund.status_code == (200 if i else 409)
    saved = await session.get(Order, order["id"])
    assert [row.status for row in saved.lines] == ["return_declined", "refunded"]
    assert (await session.get(InventoryItem, saved.lines[1].inventory_item_id)).status == "disabled"
