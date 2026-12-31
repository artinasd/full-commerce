"""Checkout acceptance checks from docs/reuse-audit.md, included in the standard suite."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models import InventoryItem, Notification, Plan, Product, PromoCode, User
from app.services import orders, wallet


@pytest.fixture(autouse=True)
def isolate_providers(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "test")
    monkeypatch.setattr(settings, "zarinpal_merchant_id", "")
    monkeypatch.setattr(settings, "telegram_live_feed_chat_id", "")
    monkeypatch.setattr(settings, "telegram_admin_chat_id", "")
    monkeypatch.setattr(settings, "crypto_usdt_trc20_address", "demo-only")
    monkeypatch.setattr(settings, "rate_source", "manual")


async def buyer_and_plan(session, catalog):
    buyer = User(email="customer@example.com", referral_code="BUYER", wallet_balance=10_000_000)
    session.add(buyer)
    await session.flush()
    return buyer, await session.get(Plan, catalog["plan_id"])


async def test_late_payment_does_not_deliver_released_stock(session, catalog):
    buyer, plan = await buyer_and_plan(session, catalog)
    order, payment = await orders.create_order(session, buyer, plan, "rial")
    item = await session.get(InventoryItem, order.inventory_item_id)
    item.reserved_until = datetime.now(UTC) - timedelta(seconds=30)
    assert await orders.release_expired(session) == 1
    assert item.status == "available"
    await orders.mark_paid(session, payment, reference="delayed settlement")
    assert order.status != "delivered" or (item.order_id == order.id and item.status == "sold")


async def test_two_wallet_credits_preserve_both_amounts(session_factory, catalog):
    async with session_factory() as first, session_factory() as second:
        buyer, _ = await buyer_and_plan(first, catalog)
        await first.commit()
        other_view = await second.get(User, buyer.id)
        await wallet.credit(first, buyer, 100, kind="topup", reference="first")
        await first.commit()
        await wallet.credit(second, other_view, 200, kind="topup", reference="second")
        await second.commit()
        await first.refresh(buyer)
        assert buyer.wallet_balance == 10_000_300


async def test_cancelled_checkout_restores_single_use_code(session, catalog):
    buyer, plan = await buyer_and_plan(session, catalog)
    promo = PromoCode(code="AUDIT", value=10, max_uses=1)
    session.add(promo)
    order, _ = await orders.create_order(session, buyer, plan, "rial", promo_code=promo.code)
    await orders.cancel_order(session, buyer, order.id)
    await session.refresh(promo)
    assert promo.used_count == 0


async def test_advertised_ten_percent_discount_applies_to_usdt(session, catalog):
    buyer, plan = await buyer_and_plan(session, catalog)
    session.add(PromoCode(code="AUDIT", value=10))
    order, payment = await orders.create_order(session, buyer, plan, "crypto", promo_code="AUDIT")
    assert order.amount_irr == 621_000
    assert payment.amount == 1161  # 90% of the fixture's 12.90 USDT, in hundredths


async def test_crypto_topup_uses_configured_network_or_declines(client, auth_headers):
    response = await client.post(
        "/api/wallet/topup", headers=auth_headers, json={"amount_irr": 1_000_000, "gateway": "crypto"}
    )
    if response.status_code in {400, 422, 503}:
        return
    assert response.status_code == 201
    assert response.json()["payload"].get("network") == "TRC20"


async def test_hidden_product_cannot_start_new_purchase(session, catalog):
    buyer, plan = await buyer_and_plan(session, catalog)
    product = await session.get(Product, plan.product_id)
    product.is_active = False
    await session.commit()
    with pytest.raises(orders.OrderError):
        await orders.create_order(session, buyer, plan, "rial")


async def test_live_feed_preserves_buyer_receipt(session, catalog, monkeypatch):
    monkeypatch.setattr(get_settings(), "telegram_live_feed_chat_id", "123")
    buyer, plan = await buyer_and_plan(session, catalog)
    await orders.create_order(session, buyer, plan, "wallet")
    kinds = list(await session.scalars(select(Notification.kind)))
    assert sorted(kinds) == ["live_order_feed", "order_paid"]


async def test_order_keeps_purchased_duration(session, catalog):
    buyer, plan = await buyer_and_plan(session, catalog)
    order, payment = await orders.create_order(session, buyer, plan, "rial")
    purchased_days = plan.duration_days
    plan.duration_days = 1
    await session.commit()
    await orders.mark_paid(session, payment, reference="confirmed")
    assert order.expires_at - order.paid_at == timedelta(days=purchased_days)


async def test_one_reminder_per_subscription_after_renewal(session, catalog):
    buyer, plan = await buyer_and_plan(session, catalog)
    original, _ = await orders.create_order(session, buyer, plan, "wallet")
    renewal, _ = await orders.create_order(session, buyer, plan, "wallet", renewal_of_order_id=original.id)
    assert original.inventory_item_id == renewal.inventory_item_id
    original.expires_at = renewal.expires_at = datetime.now(UTC) + timedelta(hours=12)
    await session.commit()
    assert await orders.renew_reminders(session) == 1
