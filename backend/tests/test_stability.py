from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select

from app.core.cache import cache
from app.core.config import Settings, get_settings
from app.models import AuthToken, Notification, Plan, Product, User
from app.services import compare, notifications, sms


async def test_recovery_revokes_access_and_sibling_links(client, session, auth_headers):
    for _ in range(2):
        await client.post("/api/auth/forgot-password", json={"email": "buyer@example.com"})
    notes = await session.scalars(select(Notification).where(Notification.kind == "password_reset"))
    links = [parse_qs(urlparse(note.payload["reset_url"]).query)["token"][0] for note in notes]
    assert len(links) == 2
    for link, status in zip(links, [200, 400], strict=True):
        response = await client.post(
            "/api/auth/reset-password", json={"token": link, "new_password": "different123"}
        )
        assert response.status_code == status
    assert (await client.get("/api/auth/me", headers=auth_headers)).status_code == 401


async def test_expired_email_links_admin_redaction_and_retry(client, session, auth_headers):
    user = await session.scalar(select(User))
    user.is_admin = True
    await session.commit()
    await client.post("/api/auth/send-verification", headers=auth_headers)
    await client.post("/api/auth/forgot-password", json={"email": user.email})
    rows = (await client.get("/api/admin/notifications", headers=auth_headers)).json()
    auth_rows = [row for row in rows if row["kind"] in {"email_verify", "password_reset"}]
    assert len(auth_rows) == 2 and all(row["payload"] == {} for row in auth_rows)
    for row in auth_rows:
        result = await client.post(f"/api/admin/notifications/{row['id']}/retry", headers=auth_headers)
        assert result.status_code == 409
    for token in await session.scalars(select(AuthToken)):
        token.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await session.commit()
    for note in await session.scalars(select(Notification).where(Notification.kind.in_(("email_verify", "password_reset")))):
        reset = note.kind == "password_reset"
        url = urlparse(note.payload["reset_url" if reset else "verify_url"])
        body = {"token": parse_qs(url.query)["token"][0], "new_password": "password123"}
        assert (await client.post("/api/auth" + url.path, json=body)).status_code == 400


async def test_support_scoped_access(client, session, auth_headers, monkeypatch):
    user = await session.scalar(select(User))
    monkeypatch.setattr(get_settings(), "support_staff_ids", user.id)
    assert (await client.get("/api/auth/me", headers=auth_headers)).json()["is_support"]
    assert (await client.get("/api/admin/tickets", headers=auth_headers)).status_code == 200
    for path in ["products", "orders", "users", "inventory", "notifications"]:
        assert (await client.get("/api/admin/" + path, headers=auth_headers)).status_code == 403


async def test_sms_unavailable_or_delivery_failed(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "production")
    body = {"phone": "09123456789"}
    assert not (await client.get("/api/auth/methods")).json()["mobile"]
    assert (await client.post("/api/auth/mobile/request", json=body)).status_code == 503
    monkeypatch.setattr(settings, "sms_provider", "kavenegar")
    monkeypatch.setattr(settings, "sms_api_key", "test")

    async def fail(*args):
        return False

    monkeypatch.setattr(sms, "send_otp_sms", fail)
    assert (await client.post("/api/auth/mobile/request", json=body)).status_code == 502
    assert await cache.get("mobile_otp:09123456789") is None


async def test_partial_delivery_retries_only_failed_channel(session, monkeypatch):
    calls = []

    async def telegram(*args):
        calls.append("telegram")
        return True

    async def email(*args):
        calls.append("email")
        return calls.count("email") == 2

    monkeypatch.setattr(notifications, "send_email", email)
    monkeypatch.setattr(notifications, "send_telegram_message", telegram)
    note = notifications.enqueue(session, "order_paid", {}, email="demo@example.com", telegram_id=123)
    await session.commit()
    assert await notifications.process_pending(session) == 0
    note.next_retry_at = None
    await session.commit()
    assert await notifications.process_pending(session) == 1
    assert calls == ["telegram", "email", "email"]


async def test_production_mail_sealed_and_erased(session, monkeypatch):
    monkeypatch.setattr(get_settings(), "environment", "production")

    async def deliver(to, subject, text, html):
        return "sensitive-link" in text

    monkeypatch.setattr(notifications, "send_email", deliver)
    note = notifications.enqueue(
        session, "password_reset", {"reset_url": "sensitive-link"}, email="demo@example.com"
    )
    await session.commit()
    assert "sensitive-link" not in str(note.payload)
    assert await notifications.process_pending(session) == 1
    assert note.payload == {}


async def test_hidden_catalog_round_trip_and_archive(client, catalog, session, auth_headers):
    owner = await session.scalar(select(User))
    owner.is_admin = True
    await session.commit()
    result = await client.post(
        "/api/orders", headers=auth_headers, json={"plan_id": catalog["plan_id"], "payment_method": "rial"}
    )
    order = result.json()["order"]
    product = await session.get(Product, catalog["product_id"])
    plan = await session.get(Plan, catalog["plan_id"])
    product.name, plan.name, plan.sort_order = "New name", "New term", 9
    product.is_active = plan.is_active = False
    await session.commit()
    assert not (await client.get("/api/products")).json()
    record = (await client.get("/api/admin/products", headers=auth_headers)).json()[0]
    assert not record["is_active"] and not record["plans"][0]["is_active"]
    assert record["plans"][0]["sort_order"] == 9
    for resource, data in [("products", record), ("plans", dict(record["plans"][0], product_id=product.id))]:
        response = await client.put(
            f"/api/admin/{resource}/{data['id']}", headers=auth_headers, json={**data, "is_active": True}
        )
        assert response.status_code == 200
        if resource == "products":
            # The legacy account page can remain visible during restoration,
            # but an inactive plan must never appear as an offer.
            restored = await client.get("/api/products/" + product.slug)
            assert restored.is_success and restored.json()["plans"] == []
            blocked = await client.post(
                "/api/orders", headers=auth_headers, json={"plan_id": plan.id, "payment_method": "rial"}
            )
            assert blocked.status_code in {400, 404, 409, 422}
    assert (await client.get("/api/products")).json()[0]["plans"][0]["name"] == "New term"
    invoice = await client.get(f"/api/orders/{order['id']}/invoice", headers=auth_headers)
    assert "ChatGPT Plus" in invoice.text and "New name" not in invoice.text


async def test_bulk_restock_deduplicates_and_checks_plan(client, catalog, session, auth_headers):
    owner = await session.scalar(select(User))
    owner.is_admin = True
    await session.commit()
    url = "/api/products/chatgpt-plus/stock-alert"
    assert (await client.post(url, headers=auth_headers, json={"plan_id": "wrong"})).status_code == 400
    ids = set()
    for _ in range(2):
        response = await client.post(url, headers=auth_headers, json={"plan_id": catalog["plan_id"]})
        ids.add(response.json()["id"])
    assert len(ids) == 1
    response = await client.post(
        "/api/admin/inventory/import",
        headers=auth_headers,
        json={
            "format": "csv",
            "content": "email,password\nnew@example.com,test",
            "plan_id": catalog["plan_id"],
        },
    )
    assert response.status_code == 201 and response.json()["added"] == 1
    inbox = (await client.get("/api/auth/inbox", headers=auth_headers)).json()
    assert len(inbox) == 1 and "ChatGPT Plus" in inbox[0]["text"]


def test_production_placeholders_and_environment_typo():
    with pytest.raises(RuntimeError):
        Settings(environment="production", secret_key="change-me" * 10).validate_startup()
    with pytest.raises(RuntimeError):
        Settings(environment="prodution").validate_startup()


def test_bounded_comparison_index():
    products = [Product(slug=f"p-{i}", name=f"Item {i}") for i in range(1000)]
    for product in products:
        product.brand, product.accent = "", "#000000"
        product.min_price_irr, product.stock = 10, 0
    assert len(compare.list_comparisons(products)) == 60
    related = compare.list_comparisons(products, slug="p-999", limit=6)
    assert len(related) == 6 and all(item.b.slug == "p-999" for item in related)


async def test_history_offsets_and_admin_lookup(catalog, client, session, auth_headers):
    from app.models import Order

    user = await session.scalar(select(User))
    user.is_admin = True
    for i in range(501):
        session.add(
            Order(
                id=f"receipt-{i:04}",
                amount_irr=1000,
                user_id=user.id,
                plan_id=catalog["plan_id"],
                created_at=datetime(2024, 1, 1, tzinfo=UTC) + timedelta(minutes=i),
            )
        )
    await session.commit()
    summary = (await client.get("/api/orders/summary", headers=auth_headers)).json()
    assert summary["total"] == 501 and len(summary["recent"]) == 6 and not summary["active"]
    for path in ["/api/orders", "/api/admin/orders"]:
        page = await client.get(path, params={"offset": 500, "limit": 1}, headers=auth_headers)
        assert page.json()[0]["id"] == "receipt-0000"
    lookup = await client.get("/api/admin/orders?q=receipt-0000", headers=auth_headers)
    assert [row["id"] for row in lookup.json()] == ["receipt-0000"]
    users = await client.get("/api/admin/users?q=buyer", headers=auth_headers)
    assert users.json()[0]["orders_count"] == 501
    assert users.json()[0]["total_spent_irr"] == 0


async def test_bad_envelope_does_not_block_mail_queue(session, monkeypatch):
    async def deliver(*args):
        return True

    monkeypatch.setattr(notifications, "send_email", deliver)
    bad = notifications.enqueue(session, "password_reset", {"sealed": "invalid"}, email="a@example.com")
    good = notifications.enqueue(session, "order_paid", {}, email="b@example.com")
    await session.commit()
    assert await notifications.process_pending(session) == 1
    assert bad.status == "failed" and bad.payload == {}
    assert good.status == "sent"
