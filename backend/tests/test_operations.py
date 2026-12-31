from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models import InventoryItem, Order, Payment, Plan, StockMovement, User
from app.models.merchant import MerchantConfig
from app.services.preferences import preferences
from tests.test_shipping import ADDRESS, goods, intent  # noqa: F401

BASE = "/api/admin/operations"


async def test_movement_receipts_and_transfers(client, goods, session, catalog, auth_headers):  # noqa: F811
    actor, item = goods
    plan_id = item["plan_id"]
    assert (await client.get(BASE + "/inventory", headers=auth_headers)).status_code == 403
    plan = await session.get(Plan, plan_id)
    plan.barcode = "012345"
    await session.commit()

    async def stock(warehouse="main"):
        response = await client.get(
            BASE + "/inventory", headers=actor, params={"q": "012345", "warehouse": warehouse}
        )
        assert response.status_code == 200, response.text
        return response.json()["items"][0]

    assert (await stock())["unknown"] == 3
    depot = {"name": "شعبه دو"}
    assert (await client.post(BASE + "/warehouses", headers=actor, json=depot)).status_code == 409
    prefs = await preferences(session)
    prefs.multi_warehouse = True
    session.add(
        MerchantConfig(profile=get_settings().store.id, settings=prefs.model_dump(mode="json"), revision=1)
    )
    await session.commit()
    second = (await client.post(BASE + "/warehouses", headers=actor, json=depot)).json()["id"]

    async def move(kind, quantity, expected, code=200, **opts):
        body = {
            "kind": kind,
            "quantity": quantity,
            "expected_available": expected,
            "reason": "شمارش دستی",
            "plan_id": plan_id,
        }
        response = await client.post(BASE + "/adjust", headers=actor, json=[{**body, **opts}])
        assert response.status_code == code, response.text

    await move("correct", 1, 3)
    await move("correct", 0, 3, 409)
    await move("purchase", 3, 1, unit_cost_irr=6_000_000_000_000_000, supplier="supplier", receipt="S-300")
    assert (await stock())["value_irr"] == "18000000000000000"
    await move("transfer", 1, 4, to_warehouse_id=second)
    assert (await stock(second))["available"] == 1
    await move("damage", 1, 3)
    await move("loss", 1, 2)
    await move("decrease", 2, 1, 409)
    await move("decrease", 1, 3, 409, plan_id=catalog["plan_id"])
    totals = await stock()
    assert totals["damaged"] == totals["lost"] == totals["available"] == 1
    movements = (await client.get(BASE + "/movements?discrepancies=true", headers=actor)).json()["items"]
    assert movements[0]["movement"]["delta"] == -2 and len(movements) == 1
    mov = await session.scalar(select(StockMovement))
    mov.delta = 99
    with pytest.raises(ValueError):
        await session.flush()


async def test_order_dispatch_exchange_and_accounting(client, goods, session, auth_headers):  # noqa: F811
    staff, item = goods
    plan = await session.get(Plan, item["plan_id"])
    plan.cost_irr = 0
    await session.commit()
    purchase = await intent(client, [item], "wallet")
    response = await client.post(
        "/api/cart/checkout", headers={**auth_headers, "Idempotency-Key": "wallet-ops"}, json=purchase
    )
    order = response.json()["order"]
    oid = order["id"]
    lines = [line["id"] for line in order["lines"]]
    result = await client.get(BASE + "/orders?q=ITEM-1&line_status=processing", headers=staff)
    assert result.status_code == 200, result.text
    assert result.json()["items"][0]["id"] == oid
    details = BASE + "/orders/" + oid
    assert (await client.post(details + "/cancel", headers=staff, json={"body": "cancel"})).status_code == 409
    assert (
        await client.post(details + "/note", headers=staff, json={"body": "Internal note"})
    ).status_code == 200
    assert (await client.get(details, headers=staff)).json()["notes"][0]["body"] == "Internal note"
    assert "Internal note" not in (await client.get("/api/orders/" + oid, headers=auth_headers)).text
    saved = await session.get(Order, oid)
    assert saved.lines[0].cost_irr == 0

    async def dispatch(action, selected, code=200):
        res = await client.post(
            BASE + "/dispatch",
            headers=staff,
            json={
                "action": action,
                "parcels": [{"order_id": oid, "lines": selected, "carrier": "Post", "tracking": "ship-1"}],
            },
        )
        assert res.status_code == code, res.text

    await dispatch("ship", lines[:1])
    await dispatch("ship", lines[::-1], 409)
    await dispatch("ship", lines[1:])
    url = "/api/orders/" + oid + "/invoice?packing=true&tracking=ship-1"
    assert (await client.get(url, headers=auth_headers)).status_code == 404
    slip = await client.get(url, headers=staff)
    assert slip.text.count("ITEM-1") == 2 and ADDRESS["street"] in slip.text
    await dispatch("deliver", lines)
    path = "/orders/" + oid + "/lines/" + lines[0]
    assert (
        await client.post("/api" + path + "/return", headers=auth_headers, json={"reason": "wrong size"})
    ).status_code == 200
    for payload in [{"action": "approve", "reply": "Send back"}, {"action": "receive", "restock": True}]:
        assert (
            await client.post("/api/admin" + path + "/shipping", headers=staff, json=payload)
        ).status_code == 200
    body = dict(plan_id=plan.id, carrier="Post", tracking="new-tracking", reason="broken box")
    for code in (200, 409):
        exchange = await client.post(BASE + "/exchange/" + oid + "/" + lines[0], headers=staff, json=body)
        assert exchange.status_code == code, exchange.text
    await dispatch("deliver", lines[:1])
    updated = (await client.get("/api/orders/" + oid, headers=auth_headers)).json()
    assert updated["lines"][0]["replacement"]["tracking"] == "new-tracking"
    assert updated["lines"][0]["tracking"] == "ship-1"
    assert updated["amount_irr"] == order["amount_irr"]
    report = await client.get(BASE + "/export", headers=staff)
    assert report.content.startswith(b"\xef\xbb\xbf") and oid in report.text
    events = list(await session.scalars(select(StockMovement).where(StockMovement.order_id == oid)))
    assert sum(row.delta for row in events) == -2
    assert await session.scalar(select(InventoryItem.id).where(InventoryItem.status == "sold"))
    payment = saved.payments[0]
    decision = {"outcome": "matched", "evidence": "verified report"}
    assert (
        await client.post(BASE + "/payments/" + payment.id, headers=staff, json=decision)
    ).status_code == 200
    assert (
        await client.post(BASE + "/payments/" + payment.id, headers=staff, json=decision)
    ).status_code == 409


async def test_manual_order_and_review_queue(client, session, goods):  # noqa: F811
    staff, item = goods
    payload = {**await intent(client, [item]), "email": ADDRESS["email"]}
    headers = {**staff, "Idempotency-Key": "manual-123"}
    result = await client.post(BASE + "/manual", headers=headers, json=payload)
    assert result.status_code == 200, result.text
    assert (await client.post(BASE + "/manual", headers=headers, json=payload)).json() == result.json()
    oid = result.json()["id"]
    assert (
        await client.post(
            BASE + "/orders/" + oid + "/cancel", headers=staff, json={"body": "wrong recipient"}
        )
    ).status_code == 200
    assert (await session.get(Order, oid)).status == "cancelled"
    buyer = await session.scalar(select(User).where(User.email == ADDRESS["email"]))
    payment = Payment(
        user_id=buyer.id,
        kind="wallet",
        gateway="rial",
        status="payment_review",
        amount=124500,
        verified_at=datetime.now(UTC),
        settlement_id="test-123",
    )
    session.add(payment)
    await session.commit()
    queue = (await client.get(BASE + "/payments", headers=staff)).json()["items"]
    assert queue[0]["id"] == payment.id
    decision = {"outcome": "external_refund", "evidence": "bank receipt 123"}
    assert (
        await client.post(BASE + "/payments/" + payment.id, headers=staff, json=decision)
    ).status_code == 200
    assert not (await client.get(BASE + "/payments", headers=staff)).json()["items"]
    await session.refresh(payment)
    assert payment.amount == 124500 and payment.status == "payment_review"

