import base64
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models import InventoryItem, Order, Payment, Plan, User
from app.services import inventory, orders, payments


@pytest.fixture
async def shop(client, catalog, session, auth_headers):
    signup = await client.post("/api/auth/register", json={"email": "staff@example.com", "password": "ShopAdmin123"})
    admin = {"Authorization": "Bearer " + signup.json()["access_token"]}
    staff = await session.scalar(select(User).where(User.email == "staff@example.com"))
    staff.is_admin = True
    buyer = await session.scalar(select(User).where(User.email == "buyer@example.com"))
    buyer.wallet_balance = 5_000_000
    await session.commit()
    ids = [catalog["plan_id"]]
    for kind in ("license", "download"):
        result = await client.post("/api/admin/plans", headers=admin, json={
            "name": kind, "product_id": catalog["product_id"], "sku": kind,
            "fulfillment": kind, "price_irr": 200000, "price_usdt": "4.55",
        })
        assert result.status_code == 201, result.text
        ids.append(result.json()["id"])
    await inventory.add_items(session, ids[1], [{"license_key": "KEY-123"}])
    await session.commit()
    result = await client.post("/api/admin/plans/" + ids[2] + "/asset", headers=admin,
                               json={"filename": "book.txt", "data": base64.b64encode(b"First edition").decode()})
    assert result.status_code == 201, result.text
    return admin, [{"plan_id": key, "quantity": 1} for key in ids]


async def intent(client, items, method="rial"):
    response = await client.post("/api/cart/quote", json={"items": items})
    assert response.status_code == 200, response.text
    quote = response.json()
    return dict(items=items, expected_amount=quote["amounts"][method], payment_method=method, quote_id=quote["quote_id"])


async def buy(client, auth, payload, key="purchase-key"):
    return await client.post("/api/cart/checkout", headers={**auth, "Idempotency-Key": key}, json=payload)


async def test_mixed_delivery_and_refunds(client, session, auth_headers, shop):
    admin, items = shop
    items[0]["quantity"] = 2
    body = await intent(client, items, "wallet")
    assert body["expected_amount"] == 1780000
    response = await buy(client, auth_headers, body)
    assert response.status_code == 201, response.text
    order = response.json()["order"]
    assert order["status"] == "delivered" and len(order["lines"]) == 4
    assert (await buy(client, auth_headers, body)).json()["order"]["id"] == order["id"]
    assert "KEY-123" not in response.text
    path = "/api/orders/" + order["id"]
    urls = [path + "/lines/" + line["id"] + "/access" for line in order["lines"]]
    assert (await client.get(urls[0], headers=admin)).status_code == 404
    assert (await client.get(urls[0], headers=auth_headers)).json() != (await client.get(urls[1], headers=auth_headers)).json()
    assert (await client.get(urls[2], headers=auth_headers)).json() == {"license_key": "KEY-123"}
    assert (await client.get(urls[3], headers=auth_headers)).content == b"First edition"
    assert (await client.get(path + "/credentials", headers=auth_headers)).status_code == 400
    assert (await client.post(path + "/renew", headers=auth_headers, json={})).status_code == 400
    refund = "/api/admin/orders/" + order["id"] + "/lines/" + order["lines"][3]["id"] + "/refund"
    reason = {"reason": "requested"}
    assert (await client.post(refund, headers=auth_headers, json=reason)).status_code == 403
    for _ in range(2):
        result = await client.post(refund, headers=admin, json=reason)
        assert result.json()["status"] == "partially_refunded"
    assert (await client.get(urls[3], headers=auth_headers)).status_code == 404
    assert (await client.get(urls[2], headers=auth_headers)).status_code == 200
    assert (await client.get("/api/wallet", headers=auth_headers)).json()["balance"] == 3420000
    assert (await client.get(path + "/invoice", headers=auth_headers)).status_code == 200
    assert (await client.get("/api/admin/stats", headers=admin)).json()["revenue_irr"] == 1580000


async def test_quote_rechecked_and_cancel_releases_all(client, auth_headers, session, shop):
    _, items = shop
    assert (await client.post("/api/cart/quote", json={"items": items * 2})).status_code == 422
    body = await intent(client, items, "crypto")
    assert body["expected_amount"] == 2200
    assert (await buy(client, auth_headers, {**body, "expected_amount": 1})).status_code == 409
    plan = await session.get(Plan, items[1]["plan_id"])
    plan.name = "Changed license terms"
    await session.commit()
    assert (await buy(client, auth_headers, body)).status_code == 409
    body = await intent(client, items, "crypto")
    order = (await buy(client, auth_headers, body)).json()["order"]
    assert (await buy(client, auth_headers, {**body, "expected_amount": 2})).status_code == 409
    assert (await client.get(f"/api/orders/{order['id']}/lines/{order['lines'][1]['id']}/access",
                             headers=auth_headers)).status_code == 404
    assert (await client.post("/api/orders/" + order["id"] + "/cancel", headers=auth_headers)).status_code == 200
    for item, stock in zip(items[:2], [3, 1], strict=True):
        assert await inventory.available_count(session, item["plan_id"]) == stock
    payment = await session.get(Payment, order["payments"][0]["id"])
    await orders.mark_paid(session, payment)
    assert (await session.get(Order, order["id"])).status == "payment_review"


async def test_retry_after_init_failure_keeps_allocations(client, shop, auth_headers, monkeypatch, session):
    _, items = shop
    body = await intent(client, items)

    async def failing(*args):
        raise payments.PaymentError("unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(payments, "create_payment", failing)
        response = await buy(client, auth_headers, body)
    order = response.json()["order"]
    assert order["payments"][0]["status"] == "failed"
    path = "/api/orders/" + order["id"] + "/retry"
    headers = {**auth_headers, "Idempotency-Key": "second-attempt"}
    for _ in range(2):
        result = await client.post(path, headers=headers)
        assert result.status_code == 200, result.text
        assert result.json()["order"]["id"] == order["id"]
        assert len(result.json()["order"]["payments"]) == 2
    assert (await client.post(path, headers={**headers, "Idempotency-Key": "third-attempt"})).status_code == 409
    current = await session.get(Order, order["id"])
    current.payment_deadline = datetime.now(UTC) - timedelta(minutes=1)
    await session.commit()
    assert await orders.release_expired(session) == 1
    assert await inventory.available_count(session, items[1]["plan_id"]) == 1


async def test_lost_allocation_blocks_every_line(client, auth_headers, session, shop):
    _, items = shop
    order = (await buy(client, auth_headers, await intent(client, items))).json()["order"]
    item = await session.scalar(select(InventoryItem).where(InventoryItem.plan_id == items[1]["plan_id"]))
    item.order_id = "another-order"
    await session.commit()
    await orders.mark_paid(session, await session.get(Payment, order["payments"][0]["id"]))
    saved = await session.get(Order, order["id"])
    assert saved.status == "payment_review"
    assert all(line.status == "payment_review" for line in saved.lines)
    assert item.order_id == "another-order"
    assert await inventory.available_count(session, items[0]["plan_id"]) == 3


async def test_digital_only_without_renewals(client, session, shop, auth_headers, monkeypatch):
    from app.core.config import get_settings
    from app.core.store import load_store

    profile = load_store("gadgets").model_copy(update={"features": frozenset()})
    monkeypatch.setattr("app.core.config.load_store", lambda _: profile)
    assert get_settings().store == profile
    admin, rows = shop
    body = await intent(client, rows[1:], "crypto")
    order = (await buy(client, auth_headers, body)).json()["order"]
    assert order["currency"] == "USDT"
    assert (await client.post(f"/api/orders/{order['id']}/renew", headers=auth_headers, json={})).status_code == 404
    link = f"/api/admin/plans/{rows[2]['plan_id']}/asset"
    upload = {"filename": "new.txt", "data": base64.b64encode(b"Second edition").decode()}
    assert (await client.post(link, headers=auth_headers, json=upload)).status_code == 403
    assert (await client.post(link, headers=admin, json=upload)).status_code == 201
    payment = await session.get(Payment, order["payments"][0]["id"])
    await orders.mark_paid(session, payment)
    path = "/api/orders/" + order["id"] + "/lines/"
    line_ids = [line["id"] for line in order["lines"]]
    original = await client.get(path + line_ids[1] + "/access", headers=auth_headers)
    assert original.content == b"First edition"
    assert "no-store" in original.headers["cache-control"]
    refund_path = "/api/admin/orders/" + order["id"] + "/lines/"
    reason = {"reason": "Refund confirmed"}
    assert (await client.post(refund_path + line_ids[0] + "/refund", headers=admin, json=reason)).status_code == 422
    reason["reference"] = "demo-refund"
    for line_id, status in zip(line_ids, (200, 409), strict=True):
        response = await client.post(refund_path + line_id + "/refund", headers=admin, json=reason)
        assert response.status_code == status
    stats = (await client.get("/api/admin/analytics", headers=admin)).json()
    assert stats["settlement_minor_units"]["USDT"] == {"gross": 910, "net": 455, "refunded": 455}
    assert (await client.get(path + line_ids[1] + "/access", headers=auth_headers)).content == b"First edition"
    assert (await client.get(path + line_ids[0] + "/access", headers=auth_headers)).status_code == 404
