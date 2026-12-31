from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.config import Settings
from app.core.security import create_access_token
from app.core.store import load_store
from app.models import Notification, Order, OrderLine, User, WalletTransaction
from app.models.baskets import CustomerCart
from app.models.retention import RetentionAccount, RetentionAward, RetentionSettings
from app.services import notifications, retention, retention_jobs


@pytest.fixture
def enabled_store(monkeypatch):
    base = load_store("retail")
    store = base.model_copy(update={
        "providers": base.providers | {"wallet"}, "commerce": base.commerce.model_copy(update={
            "retention": True, "fulfillments": base.commerce.fulfillments | {"account"},
        }),
    })
    monkeypatch.setattr(Settings, "store", property(lambda _: store))
    return store


async def make_user(session, name, *, created_at=None, admin=False):
    user = User(email=f"{name}@example.com", email_verified=True, is_admin=admin,
                referral_code=uuid4().hex[:8].upper(), created_at=created_at or datetime.now(UTC))
    session.add(user)
    await session.flush()
    return user


def headers(user):
    return {"Authorization": f"Bearer {create_access_token(user.id, is_admin=user.is_admin)}"}


async def order_with_lines(session, user, plan_id, now, amounts, *, status="delivered"):
    order = Order(user_id=user.id, plan_id=plan_id, is_cart=True, status=status,
                  paid_at=None if status == "expired" else now, cancelled_at=now if status == "expired" else None,
                  created_at=now - timedelta(minutes=10), amount_irr=sum(amounts) + len(amounts) * 239)
    order.lines = [OrderLine(plan_id=plan_id, position=i, currency="IRR", amount=amount + 239, amount_irr=amount,
                             freight=140, tax=99, fulfillment="account", status=status)
                   for i, amount in enumerate(amounts)]
    session.add(order)
    await session.flush()
    return order


async def configure(session, profile, **kwargs):
    session.add(RetentionSettings(profile=profile.id, revision=1, settings=retention.Rules(**kwargs).model_dump()))
    await session.commit()


async def test_settlement_refund_debt_and_expiry(session, catalog, enabled_store):
    await configure(session, enabled_store, points_enabled=True, expiry_days=5, points_per_step=10,
                    spend_step_irr=10_000, credit_irr_per_point=250, referral_points=3,
                    tiers=[{"label": "طلایی", "minimum_irr": 10_000, "multiplier_bps": 20_000}])
    now = datetime.now(UTC)
    referrer = await make_user(session, "referrer", created_at=now - timedelta(days=1))
    buyer = await make_user(session, "buyer")
    inviter = await retention.account_for_update(session, buyer.id)
    inviter.referrer_id = referrer.id
    order = await order_with_lines(session, buyer, catalog["plan_id"], now, [3_100, 8_100])
    await retention.on_order_settled(session, order, now)
    await retention.on_order_settled(session, order, now)
    await session.commit()
    rewards = await retention.summary(session, buyer)
    assert rewards["available_points"] == 11
    assert rewards["qualifying_spend_irr"] == 11_200  # Excludes allocated tax and freight.
    assert rewards["tier"].label == "طلایی"
    assert (await retention.summary(session, referrer))["available_points"] == 3

    key = str(uuid4())
    await retention.redeem_points(session, buyer, 10, key, now)
    await retention.redeem_points(session, buyer, 10, key, now)
    order.lines[0].refunded_at = now
    await retention.on_order_refunded(session, order, order.lines[0].id, now)
    await retention.on_order_refunded(session, order, order.lines[0].id, now)
    await session.commit()
    rewards = await retention.summary(session, buyer)
    assert rewards["available_points"] == 0
    assert rewards["debt_points"] == 2
    assert rewards["tier"] is None
    assert rewards["qualifying_spend_irr"] == 8_100
    assert (await retention.summary(session, referrer))["available_points"] == 3
    assert buyer.wallet_balance == 2_500

    order.lines[1].refunded_at = now
    await retention.on_order_refunded(session, order, order.lines[1].id, now)
    again = await order_with_lines(session, buyer, catalog["plan_id"], now, [30_000])
    await retention.on_order_settled(session, again, now)
    await session.commit()
    assert (await retention.summary(session, buyer))["available_points"] == 20
    assert (await retention.summary(session, referrer))["available_points"] == 0
    assert (await retention.summary(session, buyer))["debt_points"] == 0
    record = await session.scalar(select(RetentionAward).where(RetentionAward.order_id == again.id))
    record.expires_at = now - timedelta(seconds=1)
    await session.commit()
    assert (await retention.summary(session, buyer))["available_points"] == 0
    assert await retention_jobs.expire_rewards(session) == 1
    assert await retention_jobs.expire_rewards(session) == 0
    assert any(entry["kind"] == "expired" for entry in (await retention.summary(session, buyer))["entries"])


async def test_private_settings_voucher_and_idempotent_claim(client, session, enabled_store):
    buyer = await make_user(session, "buyer")
    other = await make_user(session, "other")
    admin = await make_user(session, "owner", admin=True)
    marketer = await make_user(session, "marketer", admin=True)
    marketer.staff_role = "marketing"
    await session.commit()
    url = "/api/admin/retention"
    settings = {"revision": 0, "settings": {"gift_vouchers": True}}
    assert (await client.get(url, headers=headers(buyer))).status_code == 403
    assert (await client.put(url, headers=headers(marketer), json=settings)).status_code == 403
    assert (await client.put(url, headers=headers(admin), json=settings)).status_code == 200
    assert (await client.put(url, headers=headers(admin), json=settings)).status_code == 409
    issue = await client.post(url + "/vouchers", headers=headers(admin), json={
        "label": "هدیه", "recipient": buyer.email, "amount_irr": 15_400, "valid_days": 10,
    })
    assert issue.status_code == 201, issue.text
    code = issue.json()["code"]
    view = await client.get(url, headers=headers(admin))
    assert code not in view.text
    assert view.headers["Cache-Control"] == "private, no-store"
    claim = "/api/account/retention/vouchers/claim"
    assert (await client.post(claim, headers=headers(other), json={"code": code})).status_code == 409
    for _ in range(2):
        result = await client.post(claim, headers=headers(buyer), json={"code": code})
        assert result.status_code == 200, result.text
        assert len(result.json()["entries"]) == 1
    await session.refresh(buyer)
    transactions = (await session.scalars(select(WalletTransaction).where(WalletTransaction.user_id == buyer.id))).all()
    assert buyer.wallet_balance == 15_400 and len(transactions) == 1
    revoke = url + f"/vouchers/{issue.json()['voucher']['id']}/revoke"
    assert (await client.post(revoke, headers=headers(admin))).status_code == 409


async def test_abandonment_and_segmentation_require_explicit_current_consent(
    session, catalog, enabled_store, monkeypatch,
):
    await configure(session, enabled_store, recovery_hours=1, reengagement_days=8, reengagement_tag="ویژه")
    now = datetime.now(UTC)
    buyer = await make_user(session, "buyer")
    buyer.tags = ["ویژه"]
    ordinary = await make_user(session, "ordinary")
    ordinary.tags = ["غیرویژه"]
    await order_with_lines(session, buyer, catalog["plan_id"], now - timedelta(hours=2), [20_000], status="expired")
    await order_with_lines(session, buyer, catalog["plan_id"], now - timedelta(days=9), [20_000])
    await order_with_lines(session, ordinary, catalog["plan_id"], now - timedelta(days=9), [20_000])
    await session.commit()
    assert await retention_jobs.queue_campaigns(session) == 0  # Old contact preference alone is insufficient.
    session.add(RetentionAccount(user_id=buyer.id, email_consent=True, consent_at=now))
    session.add(RetentionAccount(user_id=ordinary.id, email_consent=True, consent_at=now))
    await session.commit()

    assert await retention_jobs.queue_campaigns(session) == 2
    assert await retention_jobs.queue_campaigns(session) == 0
    messages = (await session.scalars(select(Notification))).all()
    assert {row.kind for row in messages} == {retention_jobs.RECOVERY, retention_jobs.REENGAGE}
    assert all(row.user_id == buyer.id for row in messages)
    assert any("%3Frecover%3D" in row.payload["url"] for row in messages)

    async def prohibited_send(*_args, **_kwargs):
        raise AssertionError("Opt-out must suppress previously queued marketing messages")

    buyer.marketing_email_opt_in = False
    await session.commit()
    monkeypatch.setattr(notifications, "send_email", prohibited_send)
    assert await notifications.process_pending(session) == 0
    assert all(row.status == "skipped" for row in messages)


async def test_abandoned_persisted_cart_recovery_is_bound_to_revision(session, catalog, enabled_store):
    await configure(session, enabled_store, recovery_hours=1)
    now = datetime.now(UTC)
    buyer = await make_user(session, "persistent-buyer")
    session.add(RetentionAccount(user_id=buyer.id, email_consent=True, consent_at=now))
    cart = CustomerCart(user_id=buyer.id, revision=2, items=[{"plan_id": catalog["plan_id"], "quantity": 1}],
                        updated_at=now - timedelta(hours=2))
    session.add(cart)
    await session.commit()
    assert await retention_jobs.queue_campaigns(session) == 1
    note = await session.scalar(select(Notification))
    assert note.payload["cart_revision"] == 2
    assert note.payload["url"].endswith("/login?next=%2Fcart")
    assert await retention_jobs.delivery_channels(session, note, buyer) == (True, False)
    cart.revision += 1
    cart.items = []
    await session.commit()
    assert await retention_jobs.delivery_channels(session, note, buyer) == (False, False)


async def test_disabled_profile_does_not_expose_rewards(client, session):
    buyer = await make_user(session, "buyer")
    await session.commit()
    assert (await client.get("/api/account/retention", headers=headers(buyer))).status_code == 404
    assert await retention_jobs.queue_campaigns(session) == 0


async def test_referrals_allow_existing_customers_and_reject_cycles(client, session, enabled_store):
    await configure(session, enabled_store, referral_points=3)
    users = [await make_user(session, name) for name in ("alice", "bob", "charlie")]
    await session.commit()
    url = "/api/account/retention/referral"
    first = await client.post(url, headers=headers(users[0]), json={"code": users[1].referral_code})
    second = await client.post(url, headers=headers(users[1]), json={"code": users[2].referral_code})
    cycle = await client.post(url, headers=headers(users[2]), json={"code": users[0].referral_code})
    assert first.status_code == second.status_code == 200
    assert cycle.status_code == 422


async def test_zarinpal_demo_settlement_and_real_refund_api_update_loyalty(client, session, catalog, enabled_store):
    await configure(session, enabled_store, points_enabled=True, points_per_step=2)
    buyer = await make_user(session, "zarinpal-buyer")
    admin = await make_user(session, "zarinpal-operator", admin=True)
    await session.commit()
    basket = {"items": [{"plan_id": catalog["plan_id"], "quantity": 1}]}
    quote = await client.post("/api/cart/quote", headers=headers(buyer), json=basket)
    assert quote.status_code == 200, quote.text
    payment = await client.post("/api/cart/checkout", headers={**headers(buyer), "Idempotency-Key": str(uuid4())}, json={
        **basket, "quote_id": quote.json()["quote_id"], "expected_amount": quote.json()["amounts"]["rial"],
        "payment_method": "rial",
    })
    assert payment.status_code == 201, payment.text
    receipt = payment.json()
    rewards_url = "/api/account/retention"
    assert (await client.get(rewards_url, headers=headers(buyer))).json()["available_points"] == 0
    for _ in range(2):
        paid = await client.get(f"/api/payments/mock/{receipt['payment']['id']}/pay")
        assert paid.status_code == 302, paid.text
    accrued = (await client.get(rewards_url, headers=headers(buyer))).json()
    assert accrued["available_points"] == 13
    assert len(accrued["entries"]) == 1
    order_id = receipt["order"]["id"]
    line_id = receipt["order"]["lines"][0]["id"]
    returned = await client.post(f"/api/admin/orders/{order_id}/lines/{line_id}/refund", headers=headers(admin), json={
        "reference": "test-zarinpal-refund", "reason": "بازپرداخت آزمایشی",
    })
    assert returned.status_code == 200, returned.text
    result = (await client.get(rewards_url, headers=headers(buyer))).json()
    assert result["available_points"] == 0
    assert {row["kind"] for row in result["entries"]} == {"purchase", "reversed"}
