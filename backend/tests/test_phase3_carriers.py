"""Phase 3 carrier adapter, encrypted credential, label, and public tracking contract tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select

from app.core.jalali import fa_digits, format_iran_address, gregorian_to_jalali
from app.models import User
from app.models.phase3 import CarrierShipment, ProviderCredential
from app.services import shipping, vault
from app.services.carriers import (
    CarrierAddress,
    CarrierError,
    CarrierParcel,
    IranPostCarrierAdapter,
    TipaxCarrierAdapter,
)
from app.services.carriers import service as carrier_service
from app.services.preferences import CarrierPreferences, OriginAddress, Preferences

IRAN_ADDRESS = {
    "name": "سارا رضایی",
    "phone": "۰۹۱۲۳۴۵۶۷۸۹",
    "postal": "۱۴۷۶۶-۸۵۴۶۱",
    "email": "buyer@example.com",
    "region": "تهران",
    "city": "تهران",
    "street": "خیابان ولیعصر، کوچه بهار",
    "building_number": "۱۲",
    "unit": "۳",
    "delivery_instructions": "زنگ طبقه دوم",
}


def _ir_rules() -> shipping.Rules:
    return shipping.Rules(
        demo=False,
        guest=True,
        return_days=14,
        zones=[shipping.Zone(id="IR", label="سراسر ایران", irr=450_000, usdt_cents=0, tax_bps=0)],
        methods=[
            shipping.ShippingMethodRule(
                id="iran-post-pishtaz",
                name="پست پیشتاز",
                kind="standard",
                carrier_code="iran_post",
                pricing_mode="flat",
                base_irr=450_000,
                estimate_min_days=2,
                estimate_max_days=5,
                cod_allowed=True,
            )
        ],
    )


@pytest.fixture
async def carrier_env(client, session, catalog, auth_headers, monkeypatch):
    rules = _ir_rules()
    monkeypatch.setattr(shipping, "rules", lambda: rules)

    # Admin user with full permissions
    resp = await client.post(
        "/api/auth/register",
        json={"email": "carrier-admin@example.com", "password": "AdminPassword123!"},
    )
    assert resp.status_code == 201, resp.text
    admin_headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    admin = await session.scalar(select(User).where(User.email == "carrier-admin@example.com"))
    admin.is_admin = True

    buyer = await session.scalar(select(User).where(User.email == "buyer@example.com"))
    buyer.wallet_balance = 10_000_000
    await session.commit()

    plan_resp = await client.post(
        "/api/admin/plans",
        headers=admin_headers,
        json={
            "name": "تی‌شرت نخی",
            "product_id": catalog["product_id"],
            "sku": "SHIRT-IR-1",
            "fulfillment": "physical",
            "price_irr": 1_200_000,
            "weight_g": 400,
            "dimensions_mm": [250, 200, 50],
        },
    )
    assert plan_resp.status_code == 201, plan_resp.text
    plan_id = plan_resp.json()["id"]

    inv_resp = await client.post(
        "/api/admin/inventory",
        headers=admin_headers,
        json={"plan_id": plan_id, "items": [{}, {}, {}, {}]},
    )
    assert inv_resp.status_code == 201, inv_resp.text

    yield {"admin": admin_headers, "buyer": auth_headers, "plan_id": plan_id}
    carrier_service.clear_adapter_overrides()


async def _place_paid_physical_order(client, buyer_headers, plan_id: str, idem: str, qty: int = 1) -> dict:
    q_resp = await client.post(
        "/api/cart/quote",
        json={
            "items": [{"plan_id": plan_id, "quantity": qty}],
            "destination": "IR",
            "location": {"province": "تهران", "city": "تهران", "postal": "1476685461"},
            "shipping_method": "iran-post-pishtaz",
        },
    )
    assert q_resp.status_code == 200, q_resp.text
    quote = q_resp.json()
    order_resp = await client.post(
        "/api/cart/checkout",
        headers={**buyer_headers, "Idempotency-Key": idem},
        json={
            "items": [{"plan_id": plan_id, "quantity": qty}],
            "destination": "IR",
            "location": {"province": "تهران", "city": "تهران", "postal": "1476685461"},
            "shipping_method": "iran-post-pishtaz",
            "payment_method": "wallet",
            "expected_amount": quote["amounts"]["wallet"],
            "quote_id": quote["quote_id"],
            "address": IRAN_ADDRESS,
        },
    )
    assert order_resp.status_code == 201, order_resp.text
    return order_resp.json()["order"]


def _sample_origin() -> CarrierAddress:
    return CarrierAddress(
        name="انبار مرکزی فروشگاه",
        phone="02188001122",
        province="تهران",
        city="تهران",
        street="میدان ونک، خیابان ملاصدرا",
        postal="1991914351",
        building_number="10",
    )


def _sample_dest() -> CarrierAddress:
    return CarrierAddress(
        name="سارا رضایی",
        phone="09123456789",
        province="تهران",
        city="تهران",
        street="خیابان ولیعصر، کوچه بهار",
        postal="1476685461",
        building_number="12",
        unit="3",
    )


def _sample_parcel(cod_amount_irr: int = 0) -> CarrierParcel:
    return CarrierParcel(
        weight_g=800,
        dimensions_mm=(300, 200, 100),
        value_irr=1_200_000,
        cod_amount_irr=cod_amount_irr,
        service_type="express",
        description="سفارش تستی",
        idempotency_key="idem-tipax-001",
    )


async def test_manual_carrier_idempotency_return_status_cancel_reconcile(client, session, carrier_env):
    admin = carrier_env["admin"]
    buyer = carrier_env["buyer"]
    plan_id = carrier_env["plan_id"]

    order = await _place_paid_physical_order(client, buyer, plan_id, "manual-carrier-order-1")
    line_id = order["lines"][0]["id"]

    # Idempotent outbound shipment creation
    payload = {
        "order_id": order["id"],
        "carrier_code": "manual",
        "direction": "outbound",
        "line_ids": [line_id],
        "tracking_hint": "MNL-TEST-1001",
    }
    first = await client.post(
        "/api/admin/carriers/shipments",
        headers={**admin, "Idempotency-Key": "carrier-idem-key-001"},
        json=payload,
    )
    assert first.status_code == 201, first.text
    shipment = first.json()
    assert shipment["tracking_number"] == "MNL-TEST-1001"
    assert shipment["carrier_code"] == "manual"
    assert shipment["status"] == "created"

    # Replay returns exact same shipment and never double-books
    replay = await client.post(
        "/api/admin/carriers/shipments",
        headers={**admin, "Idempotency-Key": "carrier-idem-key-001"},
        json=payload,
    )
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == shipment["id"]
    count = len((await session.scalars(select(CarrierShipment).where(CarrierShipment.order_id == order["id"]))).all())
    assert count == 1

    # Status updates -> in_transit -> delivered
    for next_status in ("in_transit", "delivered"):
        upd = await client.post(
            f"/api/admin/carriers/shipments/{shipment['id']}/status",
            headers=admin,
            json={"status": next_status, "location": "تهران", "description": f"وضعیت {next_status}"},
        )
        assert upd.status_code == 200, upd.text
        assert upd.json()["shipment"]["status"] == next_status

    # Cannot cancel delivered shipment
    bad_cancel = await client.post(
        f"/api/admin/carriers/shipments/{shipment['id']}/cancel",
        headers=admin,
    )
    assert bad_cancel.status_code == 409

    # Reconciliation records billed fee and note
    rec = await client.post(
        f"/api/admin/carriers/shipments/{shipment['id']}/reconcile",
        headers=admin,
        json={"billed_fee_irr": 420_000, "note": "تطبیق با صورتحساب پیک"},
    )
    assert rec.status_code == 200, rec.text
    rec_data = rec.json()
    assert rec_data["billed_fee_irr"] == 420_000
    assert rec_data["reconciliation_note"] == "تطبیق با صورتحساب پیک"
    assert rec_data["reconciled_at"] is not None

    # Return shipment creation (direction="return") on delivered line
    ret = await client.post(
        "/api/admin/carriers/shipments",
        headers={**admin, "Idempotency-Key": "carrier-return-key-001"},
        json={
            "order_id": order["id"],
            "carrier_code": "manual",
            "direction": "return",
            "line_ids": [line_id],
        },
    )
    assert ret.status_code == 201, ret.text
    ret_shipment = ret.json()
    assert ret_shipment["direction"] == "return"
    assert ret_shipment["tracking_number"].startswith("RTN-")

    # Cancel the open return shipment
    cancelled = await client.post(
        f"/api/admin/carriers/shipments/{ret_shipment['id']}/cancel",
        headers=admin,
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["cancelled_at"] is not None


async def test_printable_rtl_label_and_cod_banner(client, session, carrier_env):
    admin = carrier_env["admin"]
    buyer = carrier_env["buyer"]
    plan_id = carrier_env["plan_id"]

    order = await _place_paid_physical_order(client, buyer, plan_id, "label-order-001")
    line_id = order["lines"][0]["id"]
    created = await client.post(
        "/api/admin/carriers/shipments",
        headers={**admin, "Idempotency-Key": "label-idem-key-001"},
        json={
            "order_id": order["id"],
            "carrier_code": "manual",
            "line_ids": [line_id],
            "tracking_hint": "LBL-CODE128-99",
        },
    )
    assert created.status_code == 201, created.text
    shipment_id = created.json()["id"]

    # Prepaid label
    label_resp = await client.get(f"/api/admin/carriers/shipments/{shipment_id}/label", headers=admin)
    assert label_resp.status_code == 200
    html = label_resp.text
    assert 'dir="rtl"' in html and 'lang="fa"' in html
    assert "<svg" in html
    assert "پیش‌پرداخت شده" in html
    expected_addr = format_iran_address(
        {
            "region": "تهران",
            "city": "تهران",
            "street": "خیابان ولیعصر، کوچه بهار",
            "building_number": "12",
            "unit": "3",
            "postal": "1476685461",
        }
    )
    assert expected_addr in html
    jy, jm, jd = gregorian_to_jalali(
        datetime.now(UTC).year, datetime.now(UTC).month, datetime.now(UTC).day
    )
    assert fa_digits(f"{jy:04d}/{jm:02d}") in html or fa_digits(str(jy)) in html

    # COD banner appears when shipment carries cod_amount_irr > 0
    shipment_row = await session.get(CarrierShipment, shipment_id)
    shipment_row.cod_amount_irr = 1_650_000
    await session.commit()

    cod_label = await client.get(f"/api/admin/carriers/shipments/{shipment_id}/label", headers=admin)
    assert cod_label.status_code == 200
    assert "پرداخت در محل (قابل دریافت)" in cod_label.text
    assert "۱۶۵٬۰۰۰ تومان" in cod_label.text


async def test_public_tracking_persian_digits_and_pii_protection(client, carrier_env):
    admin = carrier_env["admin"]
    buyer = carrier_env["buyer"]
    plan_id = carrier_env["plan_id"]

    order = await _place_paid_physical_order(client, buyer, plan_id, "track-order-001")
    line_id = order["lines"][0]["id"]
    created = await client.post(
        "/api/admin/carriers/shipments",
        headers={**admin, "Idempotency-Key": "track-idem-key-001"},
        json={
            "order_id": order["id"],
            "carrier_code": "manual",
            "line_ids": [line_id],
            "tracking_hint": "TRK-PUBLIC-777",
        },
    )
    assert created.status_code == 201, created.text

    # Matching Persian-digit mobile phone succeeds and hides street PII
    by_phone = await client.post(
        "/api/shipments/track",
        json={"tracking_number": "TRK-PUBLIC-777", "phone_or_postal": "۰۹۱۲-۳۴۵-۶۷۸۹"},
    )
    assert by_phone.status_code == 200, by_phone.text
    data = by_phone.json()
    assert data["tracking_number"] == "TRK-PUBLIC-777"
    assert data["destination_city"] == "تهران"
    assert data["destination_province"] == "تهران"
    assert "ولیعصر" not in json.dumps(data, ensure_ascii=False)
    assert "1476685461" not in json.dumps(data, ensure_ascii=False)
    assert "09123456789" not in json.dumps(data, ensure_ascii=False)

    # Matching Persian-digit postal code also succeeds
    by_postal = await client.post(
        "/api/shipments/track",
        json={"tracking_number": "TRK-PUBLIC-777", "phone_or_postal": "۱۴۷۶۶-۸۵۴۶۱"},
    )
    assert by_postal.status_code == 200, by_postal.text
    assert "ولیعصر" not in json.dumps(by_postal.json(), ensure_ascii=False)

    # Mismatched phone/postal returns 404
    wrong = await client.post(
        "/api/shipments/track",
        json={"tracking_number": "TRK-PUBLIC-777", "phone_or_postal": "09120000000"},
    )
    assert wrong.status_code == 404


async def test_tipax_adapter_contract_and_retryable_503():
    calls: list[tuple[str, str, dict | None]] = []
    mode = {"fail_503": False}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode()) if request.content else None
        calls.append((request.method, request.url.path, body))
        if request.url.path == "/api/OM/v3/Account/token":
            assert body == {"username": "u1", "password": "p1", "apiKey": "k1"}
            return httpx.Response(200, json={"accessToken": "tipax-jwt-token"})
        if mode["fail_503"]:
            return httpx.Response(503, json={"message": "temporarily unavailable"})
        if request.url.path == "/api/OM/v3/Pricing":
            assert request.headers.get("Authorization") == "Bearer tipax-jwt-token"
            return httpx.Response(200, json=[{"finalPrice": 980_000}])
        if request.url.path == "/api/OM/v3/Orders" and request.method == "POST":
            assert body["packages"][0]["paymentType"] == 30
            assert body["packages"][0]["codValue"] == 500_000
            return httpx.Response(
                200,
                json={"data": {"orderId": "TPX-OID-1", "trackingCode": "TPX-TRK-99", "finalPrice": 980_000}},
            )
        if request.url.path == "/api/OM/v3/Tracking/BriefTracking/TPX-TRK-99":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "status": "OutForDelivery",
                        "events": [
                            {"date": "2026-12-30T10:00:00Z", "status": "PickedUp", "city": "تهران", "title": "جمع‌آوری شد"},
                            {"date": "2026-12-30T12:00:00Z", "status": "تحویل داده شد", "city": "تهران", "title": "تحویل به گیرنده"},
                        ],
                    }
                },
            )
        return httpx.Response(404)

    adapter = TipaxCarrierAdapter(
        username="u1",
        password="p1",
        api_key="k1",
        sandbox=True,
        transport=httpx.MockTransport(handler),
    )

    # Quote exchanges token and parses fee
    quote = await adapter.quote_shipment(_sample_origin(), _sample_dest(), _sample_parcel(cod_amount_irr=500_000))
    assert quote.carrier_code == "tipax"
    assert quote.fee_irr == 980_000

    # Create reuses cached token (token endpoint called only once)
    created = await adapter.create_shipment(_sample_origin(), _sample_dest(), _sample_parcel(cod_amount_irr=500_000))
    assert created.external_shipment_id == "TPX-OID-1"
    assert created.tracking_number == "TPX-TRK-99"
    assert created.quoted_fee_irr == 980_000
    assert sum(1 for _, path, _ in calls if path.endswith("/Account/token")) == 1

    # Tracking maps English and Persian milestones
    snap = await adapter.track_shipment("TPX-TRK-99")
    assert snap.status == "out_for_delivery"
    assert [ev.status for ev in snap.events] == ["picked_up", "delivered"]

    # HTTP 503 classified as retryable CarrierError
    mode["fail_503"] = True
    with pytest.raises(CarrierError) as exc_info:
        await adapter.quote_shipment(_sample_origin(), _sample_dest(), _sample_parcel())
    assert exc_info.value.retryable is True


async def test_iran_post_fail_closed_and_contract_transport():
    unconfigured = IranPostCarrierAdapter()
    assert unconfigured.is_configured() is False
    health = await unconfigured.health_check()
    assert health["mode"] == "contract_required"
    assert health["ok"] is False
    with pytest.raises(CarrierError) as exc_info:
        await unconfigured.quote_shipment(_sample_origin(), _sample_dest(), _sample_parcel())
    assert exc_info.value.code == "iran_post_unconfigured"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-api-key") == "post-secret"
        assert request.headers.get("Authorization") == "Bearer post-secret"
        if request.url.path == "/health":
            return httpx.Response(200, json={"ok": True})
        if request.url.path == "/parcels/quote":
            body = json.loads(request.content.decode())
            assert body["contract_id"] == "C-100"
            return httpx.Response(200, json={"data": {"total_irr": 610_000, "min_days": 2, "max_days": 4}})
        if request.url.path == "/parcels":
            return httpx.Response(
                200,
                json={"data": {"id": "IP-1", "barcode": "12345678901234567890", "total_irr": 610_000}},
            )
        if request.url.path == "/parcels/track/12345678901234567890":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "status": "in_transit",
                        "events": [{"status": "in_transit", "location": "تهران", "description": "در مرکز مبادله"}],
                    }
                },
            )
        if request.url.path == "/parcels/IP-1/cancel":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404)

    configured = IranPostCarrierAdapter(
        base_url="https://post-contract.example",
        api_key="post-secret",
        contract_id="C-100",
        shop_id="S-200",
        transport=httpx.MockTransport(handler),
    )
    ok_health = await configured.health_check()
    assert ok_health["ok"] is True and ok_health["mode"] == "live"
    quote = await configured.quote_shipment(_sample_origin(), _sample_dest(), _sample_parcel())
    assert quote.fee_irr == 610_000
    created = await configured.create_shipment(_sample_origin(), _sample_dest(), _sample_parcel())
    assert created.tracking_number == "12345678901234567890"
    tracked = await configured.track_shipment(created.tracking_number)
    assert tracked.status == "in_transit" and len(tracked.events) == 1
    assert await configured.cancel_shipment(created.external_shipment_id) is True


async def test_encrypted_provider_credentials_never_expose_secrets(client, session, carrier_env, monkeypatch):
    admin = carrier_env["admin"]
    raw_password = "super-secret-tipax-password-999"
    raw_key = "tipax-api-key-secret-value-888"

    save = await client.put(
        "/api/admin/carriers/credentials/tipax",
        headers=admin,
        json={
            "secrets": {
                "username": "tipax-user",
                "password": raw_password,
                "api_key": raw_key,
                "sandbox": True,
                "base_url": "https://omtestapi.tipax.ir",
            }
        },
    )
    assert save.status_code == 200, save.text
    assert raw_password not in save.text and raw_key not in save.text

    # Stored encrypted in DB (plaintext secrets do not appear in column)
    row = await session.get(ProviderCredential, "tipax")
    assert row is not None
    assert raw_password not in row.encrypted_secrets
    assert raw_key not in row.encrypted_secrets
    decrypted = vault.decrypt_item(row.encrypted_secrets)
    assert decrypted["password"] == raw_password and decrypted["api_key"] == raw_key

    # Health check inside status endpoint must not expose raw secrets
    mock_tipax = TipaxCarrierAdapter(
        username="tipax-user",
        password=raw_password,
        api_key=raw_key,
        sandbox=True,
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"accessToken": "ok-token"})
        ),
    )
    carrier_service.set_adapter_override("tipax", mock_tipax)

    # Also ensure origins preference can serialize cleanly
    monkeypatch.setattr(
        carrier_service,
        "preferences",
        lambda _db: _async_val(
            Preferences(
                name="بازار تستی",
                contact="shop@example.com",
                logo="/logo.svg",
                accent="#111111",
                carriers=CarrierPreferences(
                    enabled_carriers=["manual", "tipax"],
                    default_carrier="manual",
                    origins=[
                        OriginAddress(
                            id="main",
                            name="انبار اصلی",
                            sender_name="فروشگاه",
                            phone="02188001122",
                            province="تهران",
                            city="تهران",
                            street="خیابان آزادی",
                            postal="1476685461",
                            is_default=True,
                        )
                    ],
                ),
            )
        ),
    )

    status_resp = await client.get("/api/admin/carriers/status", headers=admin)
    assert status_resp.status_code == 200, status_resp.text
    status_text = status_resp.text
    assert raw_password not in status_text
    assert raw_key not in status_text
    assert "tipax-user" not in status_text
    carriers_by_code = {c["carrier"]: c for c in status_resp.json()["carriers"]}
    assert carriers_by_code["manual"]["ok"] is True
    assert carriers_by_code["tipax"]["ok"] is True
    assert carriers_by_code["iran_post"]["mode"] == "contract_required"
    assert carriers_by_code["iran_post"]["ok"] is False

    # Disallowed credential key rejected with 422
    bad = await client.put(
        "/api/admin/carriers/credentials/tipax",
        headers=admin,
        json={"secrets": {"unknown_key": "value"}},
    )
    assert bad.status_code == 422


async def _async_val(val):
    return val
