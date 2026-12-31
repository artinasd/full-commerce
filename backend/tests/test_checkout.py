"""Checkout regression coverage, including the original reuse audit scenarios."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models import InventoryItem, Order, Payment, User
from app.services import payments


async def test_key_retries_return_one_order_and_one_posting(client, session, catalog, auth_headers):
    buyer = await session.scalar(select(User))
    buyer.wallet_balance = 2_000_000
    await session.commit()
    headers = {**auth_headers, "Idempotency-Key": "purchase-unique-01"}
    body = {"plan_id": catalog["plan_id"], "payment_method": "wallet", "expected_amount": 690000}
    first = await client.post("/api/orders", headers=headers, json=body)
    second = await client.post("/api/orders", headers=headers, json=body)
    assert first.status_code == second.status_code == 201
    assert first.json()["order"]["id"] == second.json()["order"]["id"]
    assert first.json()["payment"]["id"] == second.json()["payment"]["id"]
    changed = await client.post("/api/orders", headers=headers, json={**body, "payment_method": "rial"})
    assert changed.status_code == 409
    assert (await client.get("/api/products")).json()[0]["stock"] == 2
    wallet = (await client.get("/api/wallet", headers=headers)).json()
    assert wallet["balance"] == 1_310_000
    assert len(wallet["transactions"]) == 1


async def test_cancel_then_reassign_then_late_settlement(client, session, catalog, auth_headers):
    body = {"plan_id": catalog["plan_id"], "payment_method": "rial"}
    first = (await client.post("/api/orders", headers=auth_headers, json=body)).json()
    old_id = first["order"]["id"]
    assert (await client.post(f"/api/orders/{old_id}/cancel", headers=auth_headers)).status_code == 200
    old = await session.get(Order, old_id)
    item = await session.get(InventoryItem, old.inventory_item_id)
    item.created_at = datetime.now(UTC) - timedelta(days=1)
    await session.commit()
    second = (await client.post("/api/orders", headers=auth_headers, json=body)).json()
    await session.refresh(item)
    assert item.order_id == second["order"]["id"]
    for _ in range(2):
        await client.get(f"/api/payments/mock/{first['payment']['id']}/pay")
    await session.refresh(item)
    await session.refresh(old)
    assert old.status == "payment_review"
    assert item.status == "reserved" and item.order_id == second["order"]["id"]
    assert (await client.get(f"/api/orders/{old_id}/credentials", headers=auth_headers)).status_code == 400
    assert (await client.get(f"/api/orders/{old_id}/otp", headers=auth_headers)).status_code == 400


@pytest.mark.parametrize("field,value", [("expected_amount", 1), ("expected_duration_days", 1)])
async def test_stale_quote_does_not_reserve(client, catalog, auth_headers, field, value):
    body = {"plan_id": catalog["plan_id"], "payment_method": "rial", field: value}
    assert (await client.post("/api/orders", headers=auth_headers, json=body)).status_code == 400
    assert (await client.get("/api/products")).json()[0]["stock"] == 3


async def test_production_no_mock_paths(client, catalog, auth_headers, monkeypatch):
    cfg = get_settings()
    monkeypatch.setattr(cfg, "environment", "production")
    monkeypatch.setattr(cfg, "zarinpal_merchant_id", "")
    monkeypatch.setattr(cfg, "crypto_verified_relay_enabled", False)
    quote = (await client.get("/api/products")).json()[0]["plans"][0]["quote"]
    assert quote["amounts"] == {"wallet": 690000}
    assert (await client.get("/api/wallet/methods")).json() == []
    for method in ("rial", "bnpl", "crypto"):
        body = {
            "plan_id": catalog["plan_id"],
            "payment_method": method,
            "expected_amount": 690000,
            "expected_duration_days": 30,
            "idempotency_key": f"production-{method}",
        }
        assert (await client.post("/api/orders", json=body, headers=auth_headers)).status_code == 400
    assert (await client.get("/api/payments/bnpl/callback")).status_code == 503
    assert (await client.get("/api/products")).json()[0]["stock"] == 3


async def test_production_relay_binds_confirmation(client, auth_headers, catalog, monkeypatch):
    cfg = get_settings()
    monkeypatch.setattr(cfg, "environment", "production")
    monkeypatch.setattr(cfg, "crypto_verified_relay_enabled", True)
    monkeypatch.setattr(cfg, "crypto_webhook_secret", "s" * 40)
    monkeypatch.setattr(cfg, "crypto_usdt_trc20_address", "demo-address")
    body = {
        "plan_id": catalog["plan_id"],
        "payment_method": "crypto",
        "expected_amount": 1290,
        "expected_duration_days": 30,
        "idempotency_key": "test-crypto-01",
    }
    data = (await client.post("/api/orders", json=body, headers=auth_headers)).json()
    event = {
        "payment_id": data["payment"]["id"],
        "amount": "12.90",
        "currency": "USDT",
        "network": "TRC20",
        "address": "demo-address",
        "confirmed": True,
        "memo": data["order"]["id"],
        "tx_hash": "a" * 64,
    }
    headers = {"X-Crypto-Secret": cfg.crypto_webhook_secret}
    url = "/api/payments/webhook/crypto"
    for change in (
        {"amount": None},
        {"amount": "NaN"},
        {"amount": "13"},
        {"currency": None},
        {"confirmed": False},
        {"memo": "other"},
        {"address": "other"},
        {"network": "TON"},
    ):
        assert (await client.post(url, json={**event, **change}, headers=headers)).status_code == 400
    for _ in range(2):
        assert (await client.post(url, json=event, headers=headers)).status_code == 200
    assert (await client.post(url, json={**event, "tx_hash": "b" * 64}, headers=headers)).status_code == 409


async def test_rial_failures_never_undo_topup(client, auth_headers, session, monkeypatch):
    async def verify(payment, authority, status):
        return "settlement-01" if status == "OK" else None

    monkeypatch.setattr(payments, "verify_zarinpal", verify)
    body = {"amount_irr": 500000, "gateway": "rial", "idempotency_key": "topup-retry-1"}
    first = await client.post("/api/wallet/topup", headers=auth_headers, json=body)
    retry = await client.post("/api/wallet/topup", headers=auth_headers, json=body)
    assert first.json()["id"] == retry.json()["id"]
    payment = await session.get(Payment, first.json()["id"])
    payment.payload = {}
    payment.authority = "authority-01"
    await session.commit()
    for status in ("OK", "NOK", "OK"):
        response = await client.get(f"/api/payments/zarinpal/callback?Authority=authority-01&Status={status}")
        assert response.status_code == 302 and "paid=1" in response.headers["location"]
    wallet = (await client.get("/api/wallet", headers=auth_headers)).json()
    assert wallet["balance"] == 500000 and len(wallet["transactions"]) == 1
