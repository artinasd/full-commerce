"""Phase 3 Zarinpal v4 contract, startup validation, recovery, resolution, partial refund & COD tests."""

from __future__ import annotations

import base64
import json
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.store import Store, load_store
from app.models import InventoryItem, Order, Payment, User
from app.models.phase3 import PaymentRefund
from app.services import accounting, merchant_reports, payments, shipping, worker
from app.services.preferences import CodPreferences, Preferences

VALID_UUID = "12345678-1234-4234-8234-123456789abc"
IRAN_ADDRESS = {
    "name": "علی محمدی",
    "phone": "09123456789",
    "postal": "1476685461",
    "email": "buyer@example.com",
    "region": "تهران",
    "city": "تهران",
    "street": "خیابان انقلاب، پلاک ۵۵",
    "building_number": "55",
    "unit": "2",
}


def _prod_base_kwargs(**overrides) -> dict:
    base = {
        "store_profile": "hooshcard",
        "environment": "production",
        "frontend_url": "https://shop.example",
        "api_url": "https://api.shop.example",
        "cors_origins": "https://shop.example",
        "secret_key": "A" * 16 + "b" * 16 + "1234567890",
        "jwt_secret": "C" * 16 + "d" * 16 + "0987654321",
        "vault_key": base64.b64encode(bytes(range(32))).decode(),
        "database_url": "postgresql+asyncpg://user:StrongPass123@db.example/store",
        "redis_url": "rediss://redis.example:6379/0",
        "smtp_host": "smtp.example",
        "smtp_from": "noreply@shop.example",
        "smtp_use_tls": True,
        "sms_provider": "disabled",
        "telegram_bot_token": "",
        "telegram_bot_internal_secret": "",
        "zarinpal_merchant_id": VALID_UUID,
        "zarinpal_sandbox": False,
        "payment_callback_base": "https://api.shop.example",
        "crypto_verified_relay_enabled": False,
    }
    base.update(overrides)
    return base


def _retail_store(providers: frozenset[str] = frozenset({"rial", "cod"})) -> Store:
    return Store(
        id="retail-test",
        theme="hooshcard",
        name="بازار نو تستی",
        locale="fa-IR",
        direction="rtl",
        timezone="Asia/Tehran",
        currency="TOMAN",
        url="https://retail.example",
        logo="/stores/retail.svg",
        accent="#175745",
        background="#f8faf6",
        contact="shop@retail.example",
        headline="تست",
        description="تست",
        terms="تست",
        privacy="تست",
        providers=providers,
        features=frozenset({"reviews", "stockAlerts", "sms"}),
        commerce={"fulfillments": frozenset({"physical", "account", "license", "download"})},
    )


def _ir_shipping_rules() -> shipping.Rules:
    return shipping.Rules(
        demo=False,
        guest=True,
        return_days=14,
        zones=[shipping.Zone(id="IR", label="سراسر ایران", irr=400_000, usdt_cents=0, tax_bps=900)],
        methods=[
            shipping.ShippingMethodRule(
                id="iran-post-pishtaz",
                name="پست پیشتاز",
                kind="standard",
                carrier_code="iran_post",
                pricing_mode="flat",
                base_irr=400_000,
                estimate_min_days=2,
                estimate_max_days=5,
                cod_allowed=True,
            ),
            shipping.ShippingMethodRule(
                id="local-pickup",
                name="تحویل حضوری",
                kind="pickup",
                carrier_code="pickup",
                pricing_mode="flat",
                base_irr=0,
                cod_allowed=False,
            ),
        ],
    )


@pytest.fixture
def zarinpal_settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "zarinpal_merchant_id", VALID_UUID)
    monkeypatch.setattr(s, "zarinpal_sandbox", True)
    monkeypatch.setattr(s, "payment_callback_base", "http://localhost:8000")
    yield s
    payments.set_transport_override(None)


@pytest.fixture
async def shop(client, session, catalog, auth_headers, monkeypatch):
    rules = _ir_shipping_rules()
    monkeypatch.setattr(shipping, "rules", lambda: rules)

    admin_reg = await client.post(
        "/api/auth/register",
        json={"email": "ops-admin@example.com", "password": "AdminPassword123!"},
    )
    assert admin_reg.status_code == 201, admin_reg.text
    admin_headers = {"Authorization": f"Bearer {admin_reg.json()['access_token']}"}
    admin = await session.scalar(select(User).where(User.email == "ops-admin@example.com"))
    admin.is_admin = True

    buyer = await session.scalar(select(User).where(User.email == "buyer@example.com"))
    buyer.wallet_balance = 20_000_000
    buyer.phone = "09123456789"
    buyer.phone_verified = True
    await session.commit()

    plan_resp = await client.post(
        "/api/admin/plans",
        headers=admin_headers,
        json={
            "name": "کتانی ورزشی",
            "product_id": catalog["product_id"],
            "sku": "SHOE-01",
            "fulfillment": "physical",
            "price_irr": 1_000_000,
            "cost_irr": 600_000,
            "weight_g": 600,
        },
    )
    assert plan_resp.status_code == 201, plan_resp.text
    plan_id = plan_resp.json()["id"]
    inv = await client.post(
        "/api/admin/inventory",
        headers=admin_headers,
        json={"plan_id": plan_id, "items": [{}, {}, {}, {}, {}]},
    )
    assert inv.status_code == 201, inv.text
    return {"admin": admin_headers, "buyer": auth_headers, "plan_id": plan_id, "digital_plan_id": catalog["plan_id"]}


async def _quote_and_checkout(
    client,
    headers,
    items: list[dict],
    *,
    method: str = "rial",
    idem: str = "zp-order-0001",
    province: str = "تهران",
    city: str = "تهران",
    shipping_method: str = "iran-post-pishtaz",
    with_address: bool = True,
):
    body: dict = {"items": items}
    if with_address:
        body.update(
            {
                "destination": "IR",
                "location": {"province": province, "city": city, "postal": "1476685461"},
                "shipping_method": shipping_method,
            }
        )
    q = await client.post("/api/cart/quote", json=body)
    assert q.status_code == 200, q.text
    quote = q.json()
    checkout_body = {
        **body,
        "payment_method": method,
        "expected_amount": quote["amounts"][method],
        "quote_id": quote["quote_id"],
        "address": {**IRAN_ADDRESS, "region": province, "city": city} if with_address else None,
    }
    res = await client.post("/api/cart/checkout", headers={**headers, "Idempotency-Key": idem}, json=checkout_body)
    return res, quote


async def _journal_rows(session, start: date, end: date) -> list[list]:
    from app.services.preferences import Accounts

    captured: list[list] = []

    class CaptureAdapter:
        def render(self, rows):
            captured.extend(rows)
            return rows

    original = accounting.ADAPTERS.get("capture")
    accounting.ADAPTERS["capture"] = CaptureAdapter()
    try:
        await accounting.journal(session, start, end, Accounts(), "capture")
    finally:
        if original is None:
            accounting.ADAPTERS.pop("capture", None)
        else:
            accounting.ADAPTERS["capture"] = original
    return captured


def test_production_startup_validation_for_rial_and_mixed_stores(monkeypatch):
    # Ensure retail shipping rules allow validation to reach Zarinpal checks
    real_retail_store = load_store("retail")
    mixed_store = _retail_store(providers=frozenset({"rial", "wallet"}))

    def fake_store(profile: str):
        if profile == "mixed-test":
            return mixed_store
        return real_retail_store

    monkeypatch.setattr("app.core.config.load_store", fake_store)

    # 1. Missing merchant ID fails
    with pytest.raises(RuntimeError, match="ZARINPAL_MERCHANT_ID"):
        Settings(**_prod_base_kwargs(store_profile="mixed-test", frontend_url="https://retail.example", zarinpal_merchant_id="")).validate_startup()

    # 2. Invalid non-UUID merchant ID fails
    with pytest.raises(RuntimeError, match="36-character UUID"):
        Settings(**_prod_base_kwargs(store_profile="mixed-test", frontend_url="https://retail.example", zarinpal_merchant_id="not-a-uuid")).validate_startup()

    # 3. Sandbox enabled fails
    with pytest.raises(RuntimeError, match="sandbox disabled"):
        Settings(**_prod_base_kwargs(store_profile="mixed-test", frontend_url="https://retail.example", zarinpal_sandbox=True)).validate_startup()

    # 4. HTTP callback base fails
    with pytest.raises(RuntimeError, match="HTTPS callbacks"):
        Settings(
            **_prod_base_kwargs(
                store_profile="mixed-test",
                frontend_url="https://retail.example",
                payment_callback_base="http://api.retail.example",
            )
        ).validate_startup()

    # Also verify missing merchant ID fails on retail-style ["rial", "cod"] store
    with pytest.raises(RuntimeError, match="ZARINPAL_MERCHANT_ID"):
        Settings(
            **_prod_base_kwargs(
                store_profile="retail",
                frontend_url="https://retail.example",
                zarinpal_merchant_id="",
            )
        ).validate_startup()


async def test_zarinpal_request_verify_100_and_101(client, session, shop, zarinpal_settings):
    seen_requests: list[tuple[str, dict]] = []
    verify_code = {"value": 100}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        seen_requests.append((request.url.path, body))
        if request.url.path == "/pg/v4/payment/request.json":
            return httpx.Response(200, json={"data": {"code": 100, "authority": "A000000000000000000000000001"}})
        if request.url.path == "/pg/v4/payment/verify.json":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "code": verify_code["value"],
                        "ref_id": 77889911,
                        "card_pan": "621986******1234",
                        "fee": 5000,
                        "fee_type": "Merchant",
                    }
                },
            )
        return httpx.Response(404)

    payments.set_transport_override(httpx.MockTransport(handler))

    res, quote = await _quote_and_checkout(
        client,
        shop["buyer"],
        [{"plan_id": shop["plan_id"], "quantity": 1}],
        method="rial",
        idem="zp-verify-100-key",
    )
    assert res.status_code == 201, res.text
    order = res.json()["order"]
    payment = res.json()["payment"]

    req_path, req_body = seen_requests[0]
    assert req_path == "/pg/v4/payment/request.json"
    assert req_body["currency"] == "IRR"
    assert req_body["amount"] == quote["amounts"]["rial"] and isinstance(req_body["amount"], int)
    assert req_body["metadata"]["order_id"] == order["id"]

    # Fresh callback -> code 100
    pay_row = await session.get(Payment, payment["id"])
    cb1 = await client.get(
        f"/api/payments/zarinpal/callback?Authority={pay_row.authority}&Status=OK",
        follow_redirects=False,
    )
    assert cb1.status_code == 302
    assert "paid=1" in cb1.headers["location"]

    await session.refresh(pay_row)
    assert pay_row.status == "paid"
    assert pay_row.settlement_id == "77889911"
    assert pay_row.payload["card_pan"] == "621986******1234"

    # Duplicate callback -> idempotent (also verify direct adapter returns already_verified=True for code 101)
    verify_code["value"] = 101
    v101 = await payments.verify_zarinpal_detailed(pay_row, pay_row.authority, "OK")
    assert v101 is not None and v101.code == 101 and v101.already_verified is True

    cb2 = await client.get(
        f"/api/payments/zarinpal/callback?Authority={pay_row.authority}&Status=OK",
        follow_redirects=False,
    )
    assert cb2.status_code == 302
    assert "paid=1" in cb2.headers["location"]


async def test_zarinpal_400_minus_51_allows_retry_and_503_keeps_pending(client, session, shop, zarinpal_settings):
    counter = {"n": 0}
    behavior = {"verify": "minus51"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/pg/v4/payment/request.json":
            counter["n"] += 1
            return httpx.Response(200, json={"data": {"code": 100, "authority": f"AUTH-RETRY-{counter['n']}"}})
        if request.url.path == "/pg/v4/payment/verify.json":
            if behavior["verify"] == "minus51":
                return httpx.Response(400, json={"data": [], "errors": {"code": -51, "message": "Session is not active"}})
            if behavior["verify"] == "503":
                return httpx.Response(503, json={"errors": {"code": -18}})
            if behavior["verify"] == "timeout":
                raise httpx.ReadTimeout("gateway timeout")
        return httpx.Response(404)

    payments.set_transport_override(httpx.MockTransport(handler))

    res, _ = await _quote_and_checkout(
        client, shop["buyer"], [{"plan_id": shop["plan_id"], "quantity": 1}], method="rial", idem="zp-retry-flow-1"
    )
    assert res.status_code == 201, res.text
    order = res.json()["order"]
    first_payment = res.json()["payment"]

    # HTTP 400 with code -51 marks failed cleanly (NOT 503)
    p1 = await session.get(Payment, first_payment["id"])
    cb = await client.get(
        f"/api/payments/zarinpal/callback?Authority={p1.authority}&Status=OK",
        follow_redirects=False,
    )
    assert cb.status_code == 302
    assert "failed=1" in cb.headers["location"]
    session.expire_all()
    p1 = await session.get(Payment, first_payment["id"])
    assert p1.status == "failed"
    assert p1.payload["zarinpal_error_code"] == -51

    # Order retry creates a fresh payment attempt cleanly
    retry_resp = await client.post(
        f"/api/orders/{order['id']}/retry",
        headers={**shop["buyer"], "Idempotency-Key": "zp-retry-attempt-2"},
    )
    assert retry_resp.status_code == 200, retry_resp.text
    second_payment = retry_resp.json()["payment"]
    assert second_payment["id"] != first_payment["id"]
    assert second_payment["status"] == "pending"

    # HTTP 503 raises 503 and leaves payment pending
    p2 = await session.get(Payment, second_payment["id"])
    behavior["verify"] = "503"
    cb_503 = await client.get(
        f"/api/payments/zarinpal/callback?Authority={p2.authority}&Status=OK",
        follow_redirects=False,
    )
    assert cb_503.status_code == 503
    session.expire_all()
    assert (await session.get(Payment, second_payment["id"])).status == "pending"

    # Timeout also raises 503 and leaves payment pending
    behavior["verify"] = "timeout"
    cb_timeout = await client.get(
        f"/api/payments/zarinpal/callback?Authority={p2.authority}&Status=OK",
        follow_redirects=False,
    )
    assert cb_timeout.status_code == 503
    session.expire_all()
    assert (await session.get(Payment, second_payment["id"])).status == "pending"


async def test_recover_interrupted_zarinpal_via_unverified_and_inquiry(client, session, shop, zarinpal_settings):
    auth_seq = {"n": 0}
    amounts: dict[str, int] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        if request.url.path == "/pg/v4/payment/request.json":
            auth_seq["n"] += 1
            auth = f"AUTH-RECOVER-{auth_seq['n']}"
            amounts[auth] = body["amount"]
            return httpx.Response(200, json={"data": {"code": 100, "authority": auth}})
        if request.url.path == "/pg/v4/payment/unVerified.json":
            return httpx.Response(
                200,
                json={"data": {"authorities": [{"authority": "AUTH-RECOVER-1", "amount": amounts["AUTH-RECOVER-1"]}]}},
            )
        if request.url.path == "/pg/v4/payment/inquiry.json":
            if body["authority"] == "AUTH-RECOVER-2":
                return httpx.Response(200, json={"data": {"status": "PAID"}})
            return httpx.Response(200, json={"data": {"status": "FAILED"}})
        if request.url.path == "/pg/v4/payment/verify.json":
            ref = 90001 if body["authority"] == "AUTH-RECOVER-1" else 90002
            return httpx.Response(200, json={"data": {"code": 100, "ref_id": ref}})
        return httpx.Response(404)

    payments.set_transport_override(httpx.MockTransport(handler))

    res1, _ = await _quote_and_checkout(
        client, shop["buyer"], [{"plan_id": shop["plan_id"], "quantity": 1}], method="rial", idem="zp-rec-unver-1"
    )
    res2, _ = await _quote_and_checkout(
        client, shop["buyer"], [{"plan_id": shop["plan_id"], "quantity": 1}], method="rial", idem="zp-rec-inq-2"
    )
    p1_id = res1.json()["payment"]["id"]
    p2_id = res2.json()["payment"]["id"]

    # Age second payment > 2 minutes so inquiry fallback picks it up
    p2 = await session.get(Payment, p2_id)
    p2.created_at = datetime.now(UTC) - timedelta(minutes=5)
    await session.commit()

    recovered = await worker.recover_interrupted_zarinpal(session)
    assert recovered == 2
    session.expire_all()
    assert (await session.get(Payment, p1_id)).status == "paid"
    assert (await session.get(Payment, p1_id)).settlement_id == "90001"
    assert (await session.get(Payment, p2_id)).status == "paid"
    assert (await session.get(Payment, p2_id)).settlement_id == "90002"


async def test_late_payment_review_and_all_resolve_actions(client, session, shop, zarinpal_settings):
    reverse_mode = {"code": 100}
    auth_seq = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/pg/v4/payment/request.json":
            auth_seq["n"] += 1
            return httpx.Response(200, json={"data": {"code": 100, "authority": f"AUTH-REV-{auth_seq['n']}"}})
        if request.url.path == "/pg/v4/payment/verify.json":
            return httpx.Response(200, json={"data": {"code": 100, "ref_id": 50000 + auth_seq["n"]}})
        if request.url.path == "/pg/v4/payment/reverse.json":
            if reverse_mode["code"] == 100:
                return httpx.Response(200, json={"data": {"code": 100}})
            return httpx.Response(400, json={"data": [], "errors": {"code": reverse_mode["code"]}})
        return httpx.Response(404)

    payments.set_transport_override(httpx.MockTransport(handler))

    async def make_review_payment(idem: str) -> tuple[str, str]:
        res, _ = await _quote_and_checkout(
            client, shop["buyer"], [{"plan_id": shop["plan_id"], "quantity": 1}], method="rial", idem=idem
        )
        assert res.status_code == 201, res.text
        oid = res.json()["order"]["id"]
        pid = res.json()["payment"]["id"]
        auth = (await session.get(Payment, pid)).authority
        # Expire reservation before callback arrives
        order_row = await session.get(Order, oid)
        order_row.payment_deadline = datetime.now(UTC) - timedelta(minutes=10)
        await session.commit()
        cb = await client.get(f"/api/payments/zarinpal/callback?Authority={auth}&Status=OK", follow_redirects=False)
        assert cb.status_code == 302 and "review=1" in cb.headers["location"]
        return oid, pid

    admin = shop["admin"]

    # 1. fulfill
    oid1, pid1 = await make_review_payment("rev-fulfill-001")
    r1 = await client.post(
        f"/api/admin/operations/payments/{pid1}/resolve",
        headers=admin,
        json={"action": "fulfill", "evidence": "موجودی جدید تخصیص داده شد"},
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["order_status"] == "processing"

    # 2. credit_wallet
    oid2, pid2 = await make_review_payment("rev-wallet-002")
    buyer_before = (await session.scalar(select(User).where(User.email == "buyer@example.com"))).wallet_balance
    p2_amount = (await session.get(Payment, pid2)).amount
    r2 = await client.post(
        f"/api/admin/operations/payments/{pid2}/resolve",
        headers=admin,
        json={"action": "credit_wallet", "evidence": "شارژ کیف پول با رضایت مشتری"},
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["order_status"] == "refunded"
    session.expire_all()
    assert (await session.scalar(select(User).where(User.email == "buyer@example.com"))).wallet_balance == buyer_before + p2_amount

    # 3. reverse_gateway: -62 IP restriction, -61 window expired, then 100 success
    oid3, pid3 = await make_review_payment("rev-gateway-003")
    reverse_mode["code"] = -62
    r3_62 = await client.post(
        f"/api/admin/operations/payments/{pid3}/resolve",
        headers=admin,
        json={"action": "reverse_gateway", "evidence": "تلاش ریورس درگاه"},
    )
    assert r3_62.status_code == 409 and "-62" in r3_62.text

    reverse_mode["code"] = -61
    r3_61 = await client.post(
        f"/api/admin/operations/payments/{pid3}/resolve",
        headers=admin,
        json={"action": "reverse_gateway", "evidence": "تلاش مجدد ریورس درگاه"},
    )
    assert r3_61.status_code == 409 and "-61" in r3_61.text

    reverse_mode["code"] = 100
    r3_ok = await client.post(
        f"/api/admin/operations/payments/{pid3}/resolve",
        headers=admin,
        json={"action": "reverse_gateway", "evidence": "ریورس موفق زرین‌پال"},
    )
    assert r3_ok.status_code == 200, r3_ok.text
    assert r3_ok.json()["outcome"] == "external_refund"
    assert r3_ok.json()["order_status"] == "refunded"

    # 4. external_refund
    oid4, pid4 = await make_review_payment("rev-bank-004")
    r4 = await client.post(
        f"/api/admin/operations/payments/{pid4}/resolve",
        headers=admin,
        json={
            "action": "external_refund",
            "evidence": "واریز پایا به شبا مشتری",
            "reference": "PAYA-2026-9988",
        },
    )
    assert r4.status_code == 200, r4.text
    assert r4.json()["outcome"] == "external_refund"
    assert r4.json()["order_status"] == "refunded"


async def test_partial_refund_without_shipping_creates_breakdown_and_balanced_journal(client, session, shop):
    admin = shop["admin"]
    res, _ = await _quote_and_checkout(
        client, shop["buyer"], [{"plan_id": shop["plan_id"], "quantity": 1}], method="wallet", idem="partial-ref-001"
    )
    assert res.status_code == 201, res.text
    order = res.json()["order"]
    line = order["lines"][0]
    oid, lid = order["id"], line["id"]

    # Ship -> deliver -> request return -> approve -> receive (so line.status == "returned")
    assert (await client.post(f"/api/admin/orders/{oid}/lines/{lid}/shipping", headers=admin, json={"action": "ship", "carrier": "پست", "tracking": "P12345"})).status_code == 200
    assert (await client.post(f"/api/admin/orders/{oid}/lines/{lid}/shipping", headers=admin, json={"action": "deliver"})).status_code == 200
    assert (await client.post(f"/api/orders/{oid}/lines/{lid}/return", headers=shop["buyer"], json={"reason": "سایز نامناسب"})).status_code == 200
    assert (await client.post(f"/api/admin/orders/{oid}/lines/{lid}/shipping", headers=admin, json={"action": "approve", "reply": "کالا را ارسال کنید"})).status_code == 200
    assert (await client.post(f"/api/admin/orders/{oid}/lines/{lid}/shipping", headers=admin, json={"action": "receive", "restock": True})).status_code == 200

    ref_resp = await client.post(
        f"/api/admin/orders/{oid}/lines/{lid}/refund",
        headers=admin,
        json={"reason": "برگشت کالا بدون کرایه", "refund_shipping": False, "method": "wallet"},
    )
    assert ref_resp.status_code == 200, ref_resp.text
    expected_refund = line["amount"] - line["freight"]
    assert ref_resp.json()["refunded_amount"] == expected_refund

    refund_row = await session.scalar(select(PaymentRefund).where(PaymentRefund.order_line_id == lid))
    assert refund_row is not None
    assert refund_row.amount_irr == expected_refund
    assert refund_row.freight_irr == 0
    assert refund_row.tax_irr == line["tax"]
    assert refund_row.merchandise_irr == 1_000_000

    today = date.today()
    rows = await _journal_rows(session, today - timedelta(days=1), today + timedelta(days=1))
    assert rows
    assert sum(r[-2] for r in rows) == sum(r[-1] for r in rows)


async def test_cod_end_to_end_eligibility_collection_failure_blocking_and_cancel(client, session, shop, monkeypatch):
    # Switch active store to a retail store with ["rial", "cod"]
    retail = _retail_store(providers=frozenset({"rial", "cod"}))
    monkeypatch.setattr("app.core.config.load_store", lambda _id: retail)

    # Set retail COD policy via merchant preferences
    cod_prefs = Preferences(
        name="بازار نو تستی",
        contact="shop@retail.example",
        logo="/stores/retail.svg",
        accent="#175745",
        cod=CodPreferences(
            enabled=True,
            min_order_irr=500_000,
            max_order_irr=5_000_000,
            fee_irr=50_000,
            eligible_provinces=["تهران"],
            eligible_cities=["تهران"],
            eligible_shipping_methods=["iran-post-pishtaz"],
            allow_guests=False,
            require_verified_phone=True,
            max_open_cod_orders=2,
            block_after_failed_deliveries=2,
        ),
    )

    async def fake_prefs(_db):
        return cod_prefs

    monkeypatch.setattr("app.services.cart.preferences", fake_prefs)

    # Digital-only cart: COD must be excluded and rejected (422)
    q_digital = await client.post("/api/cart/quote", json={"items": [{"plan_id": shop["digital_plan_id"], "quantity": 1}]})
    assert q_digital.status_code == 200, q_digital.text
    assert "cod" not in q_digital.json()["amounts"]
    bad_dig = await client.post(
        "/api/cart/checkout",
        headers={**shop["buyer"], "Idempotency-Key": "cod-digital-rej-1"},
        json={
            "items": [{"plan_id": shop["digital_plan_id"], "quantity": 1}],
            "payment_method": "cod",
            "expected_amount": 690_000,
            "quote_id": q_digital.json()["quote_id"],
        },
    )
    assert bad_dig.status_code in (409, 422)

    # Mixed cart (physical + digital): COD must be excluded and rejected (422)
    q_mixed = await client.post(
        "/api/cart/quote",
        json={
            "items": [{"plan_id": shop["plan_id"], "quantity": 1}, {"plan_id": shop["digital_plan_id"], "quantity": 1}],
            "destination": "IR",
            "location": {"province": "تهران", "city": "تهران", "postal": "1476685461"},
            "shipping_method": "iran-post-pishtaz",
        },
    )
    assert q_mixed.status_code == 200, q_mixed.text
    assert "cod" not in q_mixed.json()["amounts"]
    bad_mix = await client.post(
        "/api/cart/checkout",
        headers={**shop["buyer"], "Idempotency-Key": "cod-mixed-rej-1"},
        json={
            "items": [{"plan_id": shop["plan_id"], "quantity": 1}, {"plan_id": shop["digital_plan_id"], "quantity": 1}],
            "destination": "IR",
            "location": {"province": "تهران", "city": "تهران", "postal": "1476685461"},
            "shipping_method": "iran-post-pishtaz",
            "payment_method": "cod",
            "expected_amount": q_mixed.json()["amounts"]["rial"],
            "quote_id": q_mixed.json()["quote_id"],
            "address": IRAN_ADDRESS,
        },
    )
    assert bad_mix.status_code in (409, 422)

    # Ineligible city (اصفهان) excludes COD
    q_other_city = await client.post(
        "/api/cart/quote",
        json={
            "items": [{"plan_id": shop["plan_id"], "quantity": 1}],
            "destination": "IR",
            "location": {"province": "اصفهان", "city": "اصفهان", "postal": "8164615111"},
            "shipping_method": "iran-post-pishtaz",
        },
    )
    assert "cod" not in q_other_city.json()["amounts"]

    # Eligible Tehran physical order with qty=2 splits COD fee (50,000 -> 25,000 each)
    res_cod, q_cod = await _quote_and_checkout(
        client, shop["buyer"], [{"plan_id": shop["plan_id"], "quantity": 2}], method="cod", idem="cod-valid-001"
    )
    assert res_cod.status_code == 201, res_cod.text
    cod_order = res_cod.json()["order"]
    assert q_cod["shipping"]["cod_fee"] == 50_000
    assert [line["cod_fee"] for line in cod_order["lines"]] == [25_000, 25_000]
    assert cod_order["status"] == "processing"

    # Collect & deliver COD order -> appears in merchant_reports and balanced journal
    collect = await client.post(
        f"/api/admin/operations/cod/{cod_order['id']}",
        headers=shop["admin"],
        json={"action": "collect_and_deliver", "reference": "POS-998877", "collection_method": "pos"},
    )
    assert collect.status_code == 200, collect.text
    assert collect.json()["payment_status"] == "paid"

    today = date.today()
    rep = await merchant_reports.report(session, today - timedelta(days=1), today + timedelta(days=1), cod_prefs)
    assert int(rep["summary"]["net"]) == 2_000_000
    assert any(s["gateway"] == "cod" for s in rep["settlements"])
    jrows = await _journal_rows(session, today - timedelta(days=1), today + timedelta(days=1))
    assert jrows and sum(r[-2] for r in jrows) == sum(r[-1] for r in jrows)

    # Unshipped COD cancellation releases stock cleanly
    avail_before = len((await session.scalars(select(InventoryItem).where(InventoryItem.plan_id == shop["plan_id"], InventoryItem.status == "available"))).all())
    res_cancel, _ = await _quote_and_checkout(
        client, shop["buyer"], [{"plan_id": shop["plan_id"], "quantity": 1}], method="cod", idem="cod-cancel-001"
    )
    assert res_cancel.status_code == 201, res_cancel.text
    cancel_id = res_cancel.json()["order"]["id"]
    cancel_resp = await client.post(
        f"/api/admin/operations/orders/{cancel_id}/cancel",
        headers=shop["admin"],
        json={"body": "لغو توسط مشتری پیش از ارسال"},
    )
    assert cancel_resp.status_code == 200, cancel_resp.text
    assert cancel_resp.json()["status"] == "cancelled"
    session.expire_all()
    avail_after = len((await session.scalars(select(InventoryItem).where(InventoryItem.plan_id == shop["plan_id"], InventoryItem.status == "available"))).all())
    assert avail_after == avail_before

    # Two failed COD deliveries restock unit & block customer from COD
    for idx in (1, 2):
        r_fail, _ = await _quote_and_checkout(
            client, shop["buyer"], [{"plan_id": shop["plan_id"], "quantity": 1}], method="cod", idem=f"cod-fail-{idx}"
        )
        assert r_fail.status_code == 201, r_fail.text
        fail_oid = r_fail.json()["order"]["id"]
        f_resp = await client.post(
            f"/api/admin/operations/cod/{fail_oid}",
            headers=shop["admin"],
            json={"action": "fail_delivery", "reason": "مشتری پاسخگو نبود", "restock": True},
        )
        assert f_resp.status_code == 200, f_resp.text
    session.expire_all()
    buyer_row = await session.scalar(select(User).where(User.email == "buyer@example.com"))
    assert buyer_row.failed_cod_count == 2
    assert len((await session.scalars(select(InventoryItem).where(InventoryItem.plan_id == shop["plan_id"], InventoryItem.status == "available"))).all()) == avail_before

    # 3rd COD attempt is blocked with 403
    blocked, _ = await _quote_and_checkout(
        client, shop["buyer"], [{"plan_id": shop["plan_id"], "quantity": 1}], method="cod", idem="cod-blocked-3"
    )
    assert blocked.status_code == 403
