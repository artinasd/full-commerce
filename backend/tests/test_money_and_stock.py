"""Check merchant and provider limits independently of database capacity."""

from datetime import UTC, datetime

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import insert, select

from app.core.config import Settings, get_settings
from app.core.money import MAX_IRR, ZARINPAL_CEILING
from app.core.store import Commerce
from app.models import Order, OrderLine, Plan, User
from app.schemas.schemas import PlanIn
from app.services import checkout, inventory, shipping


@pytest.fixture
async def admin(client, auth_headers, session):
    buyer = await session.scalar(select(User))
    buyer.is_admin = True
    buyer.wallet_balance = MAX_IRR
    await session.commit()
    return auth_headers


def test_validate_limits_and_access_terms():
    for bad in [0, -1, 1001, "20", True]:
        with pytest.raises(ValidationError):
            Commerce(max_cart_units=bad)
    with pytest.raises(ValidationError):
        Settings(zarinpal_max_irr=ZARINPAL_CEILING + 1)
    with pytest.raises(ValidationError):
        Settings(zarinpal_min_irr=2000, zarinpal_max_irr=1500)
    info = {"product_id": "id", "name": "variant", "price_irr": MAX_IRR}
    for kind in ["license", "physical"]:
        assert PlanIn(**info, fulfillment=kind, duration_days=None).duration_days == 0
    for kind in ["account", "download"]:
        with pytest.raises(ValidationError):
            PlanIn(**info, fulfillment=kind, duration_days=0)
    for invalid in [True, 1.5, MAX_IRR + 1]:
        with pytest.raises(ValidationError):
            PlanIn(**{**info, "price_irr": invalid})


async def test_high_value_cart_and_refund(client, admin, session, catalog, monkeypatch):
    profile = get_settings().store
    configured = profile.model_copy(update={"commerce": Commerce(max_cart_units=30)})
    monkeypatch.setattr("app.core.config.load_store", lambda _: configured)
    zone = shipping.Zone(id="IR", label="ایران", irr=4_000_000_001, usdt_cents=0, tax_bps=1000)
    rules = shipping.Rules(demo=False, guest=True, return_days=10, zones=[zone])
    monkeypatch.setattr(shipping, "rules", lambda: rules)
    price = 30_000_000_005
    plan_response = await client.post("/api/admin/plans", headers=admin, json={
        "product_id": catalog["product_id"], "name": "کت", "sku": "COAT-1",
        "fulfillment": "physical", "price_irr": price, "compare_at_price_irr": price + 1000,
    })
    assert plan_response.status_code == 201, plan_response.text
    plan_id = plan_response.json()["id"]
    plan = await session.get(Plan, plan_id)
    assert plan.duration_days == 0 and checkout.quote(plan).amounts["wallet"] == price
    assert "rial" not in checkout.quote(plan, cart_unit=True).amounts
    plan.options = {"رنگ": "<آبی>", "اندازه": "XL"}
    plan.barcode = "000123456"
    await session.commit()
    added = await client.post("/api/admin/inventory", headers=admin, json={"plan_id": plan_id, "quantity": 1201})
    assert added.status_code == 201 and added.json() == {"added": 1201}
    data = {"items": [{"plan_id": plan_id, "quantity": 31}], "destination": "IR"}
    assert (await client.post("/api/cart/quote", json=data)).status_code == 422
    data["items"][0]["quantity"] = 30
    quote = (await client.post("/api/cart/quote", json=data)).json()
    expected = (price + 3_000_000_001) * 30 + zone.irr
    assert quote["amounts"] == {"wallet": expected}
    assert not quote["shipping"]["guest"]
    body = dict(**data, payment_method="wallet", expected_amount=expected, quote_id=quote["quote_id"],
                address=dict(name="Test buyer", phone="09121111111", postal="1476685461", email="buyer@example.com",
                             street="Sample lane", city="Tehran", region="Tehran"))
    headers = {**admin, "Idempotency-Key": "purchase-key"}
    plan.options = {"رنگ": "قرمز"}
    await session.commit()
    assert (await client.post("/api/cart/checkout", headers=headers, json=body)).status_code == 409
    plan.options = {"رنگ": "<آبی>", "اندازه": "XL"}
    await session.commit()
    result = await client.post("/api/cart/checkout", headers=headers, json=body)
    assert result.status_code == 201, result.text
    order = result.json()["order"]
    lines = order["lines"]
    assert len(lines) == 30 and sum(row["amount"] for row in lines) == expected
    assert all(row["duration_days"] is None and row["options"] == plan.options for row in lines)
    assert sum(row["freight"] for row in lines) == zone.irr
    assert await inventory.available_count(session, plan_id) == 1171
    plan.options, plan.barcode = {}, "updated"
    await session.commit()
    receipt = await client.get("/api/orders/" + order["id"] + "/invoice", headers=admin)
    assert "&lt;آبی&gt;" in receipt.text and "<آبی>" not in receipt.text and "000123456" in receipt.text
    refund = f"/api/admin/orders/{order['id']}/lines/{lines[0]['id']}/refund"
    for _ in range(2):
        assert (await client.post(refund, headers=admin, json={"reason": "test refund"})).status_code == 200
    net = expected - lines[0]["amount"]
    assert (await client.get("/api/wallet", headers=admin)).json()["balance"] == MAX_IRR - net
    analytics = (await client.get("/api/admin/analytics", headers=admin)).json()
    assert analytics["settlement_minor_units"]["IRR"] == {
        "gross": expected, "refunded": lines[0]["amount"], "net": net,
    }


async def test_sqlite_report_larger_than_bigint(client, catalog, session, admin):
    # Each valid amount is safe in JS, even though their sum no longer fits int64.
    now = datetime.now(UTC)
    buyer_id = await session.scalar(select(User.id))
    await session.execute(insert(Order), [
        dict(id=str(i), paid_at=now, user_id=buyer_id, plan_id=catalog["plan_id"], amount_irr=MAX_IRR,
             currency="IRR", status="delivered", payment_method="wallet")
        for i in range(1025)
    ])
    await session.execute(insert(OrderLine), [
        dict(order_id=str(i), position=1, plan_id=catalog["plan_id"], amount=MAX_IRR,
             amount_irr=MAX_IRR, currency="IRR", status="delivered", fulfillment="account")
        for i in range(1025)
    ])
    await session.commit()
    stats = (await client.get("/api/admin/stats", headers=admin)).json()
    assert stats["revenue_irr"] == str(MAX_IRR * 1025)
    assert len(stats["revenue_by_day"]) == 7
    day = next(row for row in stats["revenue_by_day"] if row["date"] == now.date().isoformat())
    assert day["orders"] == 1025 and day["revenue_irr"] == stats["revenue_irr"]
    analytics = (await client.get("/api/admin/analytics", headers=admin)).json()
    assert analytics["settlement_minor_units"]["IRR"]["net"] == stats["revenue_irr"]


async def test_zarinpal_request_and_confirmation(client, auth_headers, catalog, session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "zarinpal_merchant_id", "test-merchant")
    monkeypatch.setattr(settings, "zarinpal_max_irr", 690_000)
    calls = []

    async def gateway(self, url, *, json):
        calls.append((url, json))
        payload = {"authority": "A-test"} if url.endswith("/request.json") else {"ref_id": 8675}
        return httpx.Response(200, json={"data": {"code": 100, **payload}}, request=httpx.Request("POST", url))

    # Replace only outbound gateway calls, preserving the ASGI test client.
    class Gateway(httpx.AsyncClient):
        post = gateway

    monkeypatch.setattr("app.services.payments.httpx.AsyncClient", Gateway)
    item = {"plan_id": catalog["plan_id"], "quantity": 2}
    quote = (await client.post("/api/cart/quote", json={"items": [item]})).json()
    assert "rial" not in quote["amounts"]
    assert not calls
    buy = await client.post("/api/orders", headers=auth_headers, json={"plan_id": catalog["plan_id"]})
    assert buy.status_code == 201, buy.text
    assert calls[0][1]["currency"] == "IRR" and calls[0][1]["amount"] == 690_000
    for status in ("NOK", "OK", "OK"):
        await client.get(f"/api/payments/zarinpal/callback?Authority=A-test&Status={status}")
    assert len(calls) == 2 and calls[-1][1]["amount"] == 690_000
    assert calls[-1][0].endswith("/verify.json")
    saved = await client.get("/api/orders/" + buy.json()["order"]["id"], headers=auth_headers)
    assert saved.json()["status"] == "delivered"


async def test_gateway_floor_applies_to_cart_total(client, session, catalog):
    plan = await session.get(Plan, catalog["plan_id"])
    plan.price_irr = 500
    await session.commit()
    assert "rial" not in checkout.quote(plan).amounts
    quote = await client.post("/api/cart/quote", json={"items": [{"plan_id": plan.id, "quantity": 2}]})
    assert quote.json()["amounts"]["rial"] == 1000
