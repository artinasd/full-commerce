"""Phase 3 notification templates, SMS provider contracts, dedupe, retries, opt-out & Jalali invoice tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select

from app.core.jalali import fa_digits, format_iran_address, format_toman_fa, gregorian_to_jalali
from app.models import Notification, User
from app.services import notifications, shipping, sms
from app.services.sms import KavenegarSmsAdapter, MelipayamakSmsAdapter, SmsIrAdapter


@pytest.fixture
async def admin_headers(client, session):
    resp = await client.post(
        "/api/auth/register",
        json={"email": "notif-admin@example.com", "password": "AdminPassword123!"},
    )
    assert resp.status_code == 201, resp.text
    user = await session.scalar(select(User).where(User.email == "notif-admin@example.com"))
    user.is_admin = True
    await session.commit()
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_safe_template_renderer_escapes_xss():
    xss = '<script>alert("xss")</script>'
    rendered = notifications.render_safe_template(
        "سلام {{customer_name}} {{unknown_var}}",
        {"customer_name": xss, "unknown_var": "SECRET"},
        ["customer_name"],
        html_escape=True,
    )
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered
    assert "SECRET" not in rendered

    # validate_template_vars catches disallowed variables
    assert notifications.validate_template_vars("{{store_name}} {{evil}}", ["store_name"]) == ["evil"]


async def test_template_crud_preview_unknown_var_422_and_reset(client, admin_headers):
    # List catalog
    listed = await client.get("/api/admin/notifications/templates", headers=admin_headers)
    assert listed.status_code == 200, listed.text
    assert any(item["event_kind"] == "order_paid" for item in listed.json()["items"])

    # Unknown variable rejected with 422 on PUT and preview
    bad_put = await client.put(
        "/api/admin/notifications/templates/order_paid",
        headers=admin_headers,
        json={"enabled": True, "channels": {"email": True, "sms": True}, "sms_template": "کد {{hacked}}"},
    )
    assert bad_put.status_code == 422

    bad_preview = await client.post(
        "/api/admin/notifications/templates/preview",
        headers=admin_headers,
        json={"event_kind": "order_paid", "email_body": "مقدار {{secret_token}}"},
    )
    assert bad_preview.status_code == 422

    # Valid update
    ok_put = await client.put(
        "/api/admin/notifications/templates/order_paid",
        headers=admin_headers,
        json={
            "enabled": True,
            "channels": {"email": True, "sms": True, "inbox": True, "telegram": False},
            "sms_template": "سفارش {{order_id}} از {{store_name}} تأیید شد",
            "email_subject": "تأیید سفارش {{order_id}}",
            "email_body": "سلام مشتری گرامی، سفارش {{order_id}} مبلغ {{amount_toman}} تأیید شد.",
        },
    )
    assert ok_put.status_code == 200, ok_put.text

    # Live preview renders variables & escapes HTML
    preview = await client.post(
        "/api/admin/notifications/templates/preview",
        headers=admin_headers,
        json={
            "event_kind": "welcome_registered",
            "email_body": "<b>سلام</b> {{customer_name}}",
        },
    )
    assert preview.status_code == 200, preview.text
    assert "سارا رضایی" in preview.json()["email_text"]
    assert "<b>سلام</b>" not in preview.json()["email_html"]
    assert "&lt;b&gt;سلام&lt;/b&gt;" in preview.json()["email_html"]

    # Reset to default removes customization
    reset = await client.delete("/api/admin/notifications/templates/order_paid", headers=admin_headers)
    assert reset.status_code == 200
    after = await client.get("/api/admin/notifications/templates", headers=admin_headers)
    order_paid = next(item for item in after.json()["items"] if item["event_kind"] == "order_paid")
    assert order_paid["customized"] is False


async def test_sms_provider_contracts_kavenegar_melipayamak_smsir():
    # 1. Kavenegar
    kav_calls = []

    def kav_handler(req: httpx.Request) -> httpx.Response:
        kav_calls.append((req.method, req.url.path, req.content.decode()))
        if req.url.path.endswith("/account/info.json"):
            return httpx.Response(200, json={"entries": {"remaincredit": 12345}})
        return httpx.Response(200, json={"return": {"status": 200}})

    kav = KavenegarSmsAdapter("KAV-KEY", sender="10008663", template="verify", transport=httpx.MockTransport(kav_handler))
    assert await kav.send_otp("09123456789", "4567") is True
    assert await kav.send_text("09123456789", "سفارش ثبت شد") is True
    kav_health = await kav.health_check()
    assert kav_health["ok"] is True and kav_health["credit"] == 12345
    assert any("verify/lookup.json" in p for _, p, _ in kav_calls)
    assert any("sms/send.json" in p for _, p, _ in kav_calls)

    # 2. Melipayamak
    mp_calls = []

    def mp_handler(req: httpx.Request) -> httpx.Response:
        mp_calls.append((req.method, req.url.path, json.loads(req.content.decode()) if req.content else None))
        if "/receive/credit/" in req.url.path:
            return httpx.Response(200, json={"amount": 55000})
        return httpx.Response(200, json={"recId": 12345})

    mp = MelipayamakSmsAdapter("MP-KEY", sender="50004000", transport=httpx.MockTransport(mp_handler))
    assert await mp.send_otp("09123456789", "7890") is True
    assert await mp.send_text("09123456789", "ارسال شد") is True
    mp_health = await mp.health_check()
    assert mp_health["ok"] is True and mp_health["credit"] == 55000
    assert any("/api/send/otp/" in p for _, p, _ in mp_calls)
    assert any("/api/send/simple/" in p for _, p, _ in mp_calls)

    # 3. SMS.ir v1 (verify, bulk, credit)
    ir_calls = []

    def ir_handler(req: httpx.Request) -> httpx.Response:
        assert req.headers.get("x-api-key") == "SMSIR-KEY"
        body = json.loads(req.content.decode()) if req.content else None
        ir_calls.append((req.method, req.url.path, body))
        if req.url.path == "/v1/credit":
            return httpx.Response(200, json={"status": 1, "data": 420.5})
        if req.url.path == "/v1/send/verify":
            assert body["templateId"] == 100001
            assert body["parameters"] == [{"name": "Code", "value": "3210"}]
            return httpx.Response(200, json={"status": 1, "data": {"messageId": 1}})
        if req.url.path == "/v1/send/bulk":
            assert body["lineNumber"] == 30007732
            assert body["mobiles"] == ["09123456789"]
            return httpx.Response(200, json={"status": 1, "data": {"packId": "p1"}})
        return httpx.Response(404)

    ir = SmsIrAdapter("SMSIR-KEY", sender="30007732", template_id="100001", transport=httpx.MockTransport(ir_handler))
    assert await ir.send_otp("09123456789", "3210") is True
    assert await ir.send_text("09123456789", "پیام تست") is True
    ir_health = await ir.health_check()
    assert ir_health["ok"] is True and ir_health["credit"] == 420.5
    assert [p for _, p, _ in ir_calls] == ["/v1/send/verify", "/v1/send/bulk", "/v1/credit"]


async def test_enqueue_deduped_and_per_channel_retry_tracking(session, monkeypatch):
    # enqueue_deduped prevents duplicate DB rows for the same dedupe_key
    n1 = await notifications.enqueue_deduped(
        session, "order_paid", {"order_id": "ord-1", "product_name": "P"}, dedupe_key="dedupe-order-1", email="a@example.com"
    )
    await session.commit()
    n2 = await notifications.enqueue_deduped(
        session, "order_paid", {"order_id": "ord-1", "product_name": "P"}, dedupe_key="dedupe-order-1", email="a@example.com"
    )
    await session.commit()
    assert n1.id == n2.id
    all_rows = (await session.scalars(select(Notification).where(Notification.dedupe_key == "dedupe-order-1"))).all()
    assert len(all_rows) == 1

    # Per-channel retry tracking: email succeeds, SMS fails -> retry must NOT resend email
    emailed_to: list[str] = []
    sms_calls = 0
    sms_ok = {"value": False}

    async def fake_email(to, _subject, _text, _html):
        emailed_to.append(to)
        return True

    async def fake_sms(_phone, _msg):
        nonlocal sms_calls
        sms_calls += 1
        return sms_ok["value"]

    monkeypatch.setattr(notifications, "send_email", fake_email)
    monkeypatch.setattr(sms, "send_transactional_sms", fake_sms)
    monkeypatch.setattr(notifications.get_settings(), "sms_provider", "mock")

    notif = notifications.enqueue(
        session,
        "order_paid",
        {"order_id": "ord-retry-1", "product_name": "محصول"},
        email="retry@example.com",
        phone="09123456789",
    )
    await session.commit()

    # Attempt 1: email succeeds, SMS fails
    await notifications.process_pending(session)
    await session.refresh(notif)
    assert notif.status == "pending"
    assert "email" in notif.payload.get("_delivered", [])
    assert emailed_to.count("retry@example.com") == 1 and sms_calls == 1

    # Make eligible for immediate retry and let SMS succeed
    notif.next_retry_at = None
    await session.commit()
    sms_ok["value"] = True
    await notifications.process_pending(session)
    await session.refresh(notif)
    assert notif.status == "sent"
    assert set(notif.payload.get("_delivered", [])) >= {"email", "sms"}
    assert emailed_to.count("retry@example.com") == 1  # NOT re-sent!
    assert sms_calls == 2


async def test_marketing_opt_out_skips_email_and_sms(session, monkeypatch):
    email_calls: list[str] = []
    sms_calls: list[str] = []

    async def fake_email(to, _subject, _text, _html):
        email_calls.append(to)
        return True

    async def fake_sms(phone, _msg):
        sms_calls.append(phone)
        return True

    monkeypatch.setattr(notifications, "send_email", fake_email)
    monkeypatch.setattr(sms, "send_transactional_sms", fake_sms)
    monkeypatch.setattr(notifications.get_settings(), "sms_provider", "mock")

    user = User(
        email="optout@example.com",
        phone="09123456789",
        referral_code="OPTOUT01",
        marketing_email_opt_in=False,
        marketing_sms_opt_in=False,
    )
    session.add(user)
    await session.flush()

    notifications.enqueue(
        session, "abandoned_checkout_reminder", {"order_id": "ord-ab"}, user_id=user.id, email=user.email, phone=user.phone
    )
    notifications.enqueue(
        session, "renewal_reminder", {"product_name": "Pro", "expires_at": "1405/12/01"}, user_id=user.id, email=user.email, phone=user.phone
    )
    await session.commit()

    await notifications.process_pending(session)
    assert email_calls == []
    assert sms_calls == []


async def test_notifications_health_and_bulk_retry_endpoints(client, session, admin_headers):
    failed1 = Notification(kind="order_paid", payload={"order_id": "1"}, email="u1@example.com", status="failed", attempts=5)
    failed2 = Notification(kind="order_placed", payload={"order_id": "2"}, email="u2@example.com", status="failed", attempts=5)
    auth_failed = Notification(kind="password_reset", payload={}, email="u3@example.com", status="failed", attempts=5)
    session.add_all([failed1, failed2, auth_failed])
    await session.commit()

    sms.set_adapter_override(
        SmsIrAdapter(
            "TEST-KEY",
            sender="30001",
            template_id="1",
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"status": 1, "data": 99.0})),
        )
    )
    try:
        health = await client.get("/api/admin/notifications/health?probe=true", headers=admin_headers)
        assert health.status_code == 200, health.text
        data = health.json()
        assert data["sms"]["ok"] is True and data["sms"]["credit"] == 99.0
        assert data["queue"]["failed_24h"] == 3
    finally:
        sms.set_adapter_override(None)

    bulk = await client.post("/api/admin/notifications/retry-failed", headers=admin_headers)
    assert bulk.status_code == 200, bulk.text
    assert bulk.json()["retried"] == 2  # excludes password_reset AUTH_KIND

    failed1_id, failed2_id, auth_failed_id = failed1.id, failed2.id, auth_failed.id
    session.expire_all()
    assert (await session.get(Notification, failed1_id)).status == "pending"
    assert (await session.get(Notification, failed2_id)).status == "pending"
    assert (await session.get(Notification, auth_failed_id)).status == "failed"


async def test_jalali_invoice_formatting(client, session, catalog, auth_headers, admin_headers, monkeypatch):
    rules = shipping.Rules(
        demo=False,
        guest=True,
        return_days=7,
        zones=[shipping.Zone(id="IR", label="سراسر ایران", irr=450_000, usdt_cents=0, tax_bps=0)],
        methods=[
            shipping.ShippingMethodRule(
                id="iran-post-pishtaz",
                name="پست پیشتاز ویژه",
                kind="standard",
                carrier_code="iran_post",
                pricing_mode="flat",
                base_irr=450_000,
                estimate_min_days=2,
                estimate_max_days=5,
            )
        ],
    )
    monkeypatch.setattr(shipping, "rules", lambda: rules)

    buyer = await session.scalar(select(User).where(User.email == "buyer@example.com"))
    buyer.wallet_balance = 10_000_000
    await session.commit()

    plan_resp = await client.post(
        "/api/admin/plans",
        headers=admin_headers,
        json={
            "name": "کیف چرم",
            "product_id": catalog["product_id"],
            "sku": "BAG-01",
            "fulfillment": "physical",
            "price_irr": 2_000_000,
        },
    )
    assert plan_resp.status_code == 201, plan_resp.text
    plan_id = plan_resp.json()["id"]
    assert (
        await client.post("/api/admin/inventory", headers=admin_headers, json={"plan_id": plan_id, "items": [{}]})
    ).status_code == 201

    q = (
        await client.post(
            "/api/cart/quote",
            json={
                "items": [{"plan_id": plan_id, "quantity": 1}],
                "destination": "IR",
                "location": {"province": "تهران", "city": "تهران", "postal": "1476685461"},
                "shipping_method": "iran-post-pishtaz",
            },
        )
    ).json()

    addr = {
        "name": "مهدی کریمی",
        "phone": "09123456789",
        "postal": "1476685461",
        "email": "buyer@example.com",
        "region": "تهران",
        "city": "تهران",
        "street": "خیابان شریعتی",
        "building_number": "88",
        "unit": "4",
    }
    order = (
        await client.post(
            "/api/cart/checkout",
            headers={**auth_headers, "Idempotency-Key": "jalali-inv-001"},
            json={
                "items": [{"plan_id": plan_id, "quantity": 1}],
                "destination": "IR",
                "location": {"province": "تهران", "city": "تهران", "postal": "1476685461"},
                "shipping_method": "iran-post-pishtaz",
                "payment_method": "wallet",
                "expected_amount": q["amounts"]["wallet"],
                "quote_id": q["quote_id"],
                "address": addr,
            },
        )
    ).json()["order"]

    inv = await client.get(f"/api/orders/{order['id']}/invoice", headers=auth_headers)
    assert inv.status_code == 200, inv.text
    html = inv.text
    jy, _, _ = gregorian_to_jalali(datetime.now(UTC).year, datetime.now(UTC).month, datetime.now(UTC).day)
    assert fa_digits(str(jy)) in html
    assert format_iran_address(addr) in html
    assert format_toman_fa(2_450_000) in html
    assert "پست پیشتاز ویژه" in html


async def test_mobile_stock_alert_sms_restock(client, session, catalog, admin_headers, monkeypatch):
    from app.core.config import get_settings
    from app.models import StockAlert

    sent_sms: list[tuple[str, str]] = []

    async def fake_sms(phone: str, msg: str) -> bool:
        sent_sms.append((phone, msg))
        return True

    monkeypatch.setattr(sms, "send_transactional_sms", fake_sms)
    monkeypatch.setattr(get_settings(), "sms_provider", "mock")

    plan_resp = await client.post(
        "/api/admin/plans",
        headers=admin_headers,
        json={
            "name": "کالای ناموجود پیامکی",
            "product_id": catalog["product_id"],
            "sku": "SMS-ALERT-01",
            "fulfillment": "physical",
            "price_irr": 500_000,
        },
    )
    assert plan_resp.status_code == 201, plan_resp.text
    plan_id = plan_resp.json()["id"]

    # Register stock alert with Persian-digit mobile only (no email)
    sub = await client.post(
        f"/api/products/{catalog['slug']}/stock-alert",
        json={"plan_id": plan_id, "phone": "۰۹۱۲۳۴۵۶۷۸۹"},
    )
    assert sub.status_code == 201, sub.text
    alert = await session.get(StockAlert, sub.json()["id"])
    assert alert is not None
    assert alert.phone == "09123456789"
    assert alert.email is None

    # Restock triggers back_in_stock SMS delivery
    restock = await client.post(
        "/api/admin/inventory",
        headers=admin_headers,
        json={"plan_id": plan_id, "quantity": 2},
    )
    assert restock.status_code == 201, restock.text
    await notifications.process_pending(session)
    assert any(phone == "09123456789" for phone, _ in sent_sms)
    await session.refresh(alert)
    assert alert.status == "notified"
