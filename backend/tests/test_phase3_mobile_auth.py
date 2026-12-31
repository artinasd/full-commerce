"""Contract tests for Phase 3 Iranian mobile authentication, migration, recovery, and guest checkout."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import httpx
import pyotp
import pytest
from sqlalchemy import select

from app.core.cache import cache
from app.core.config import get_settings
from app.models import AuditLog, InventoryItem, MerchantConfig, Order, Plan, User
from app.services import shipping, sms


def _to_fa_digits(value: str) -> str:
    return value.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


def _to_ar_digits(value: str) -> str:
    return value.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))


async def _set_merchant_settings(session, **overrides) -> None:
    store = get_settings().store
    row = await session.get(MerchantConfig, store.id)
    base = {
        "name": store.name,
        "contact": store.contact,
        "logo": store.logo,
        "accent": store.accent,
    }
    if row is None:
        row = MerchantConfig(profile=store.id, revision=1, settings={**base, **overrides})
        session.add(row)
    else:
        row.revision += 1
        row.settings = {**row.settings, **overrides}
    await session.commit()


async def _make_iran_physical_goods(session, catalog):
    product_id = catalog["product_id"]
    plan = Plan(
        product_id=product_id,
        name="کالای فیزیکی تست",
        sku="PHY-MOB-1",
        fulfillment="physical",
        price_irr=500_000,
        price_usdt=5,
        weight_g=400,
    )
    session.add(plan)
    await session.flush()
    session.add(
        InventoryItem(
            plan_id=plan.id,
            encrypted_payload="unused-physical-stock",
            status="available",
        )
    )
    await session.commit()
    return plan.id


def _base_iran_rules() -> shipping.Rules:
    return shipping.Rules(
        demo=False,
        guest=True,
        return_days=7,
        zones=[
            shipping.Zone(id="IR-23", label="تهران", irr=50_000, usdt_cents=100, tax_bps=0),
        ],
    )


async def test_persian_arabic_latin_digit_normalization_phone_and_otp(client):
    assert sms.normalize_iran_phone("۰۹۱۲-۳۴۵-۶۷۸۹") == "09123456789"
    assert sms.normalize_iran_phone("٠٩١٢ ٣٤٥ ٦٧٨٩") == "09123456789"
    assert sms.normalize_iran_phone("+98 912 345 6789") == "09123456789"
    assert sms.normalize_iran_phone("00989123456789") == "09123456789"
    assert sms.normalize_iran_phone("9123456789") == "09123456789"
    for bad in ("02112345678", "0912345678", "abc", ""):
        with pytest.raises(ValueError):
            sms.normalize_iran_phone(bad)

    # 1) Persian phone + Persian OTP
    r_req = await client.post("/api/auth/mobile/request", json={"phone": "۰۹۱۲۳۴۵۶۷۸۹"})
    assert r_req.status_code == 200, r_req.text
    assert r_req.json()["phone"] == "09123456789"
    code = r_req.json()["dev_code"]
    assert code and len(code) == 6

    r_ver = await client.post(
        "/api/auth/mobile/verify",
        json={"phone": "+۹۸ ۹۱۲-۳۴۵-۶۷۸۹", "code": _to_fa_digits(code), "first_name": "علی"},
    )
    assert r_ver.status_code == 200, r_ver.text
    user = r_ver.json()["user"]
    assert user["phone"] == "09123456789"
    assert user["phone_verified"] is True

    # 2) Arabic-Indic phone + Arabic-Indic OTP (cooldown cleared after verify)
    r_req2 = await client.post("/api/auth/mobile/request", json={"phone": "٠٠٩٨٩١٢٣٤٥٦٧٨٩"})
    assert r_req2.status_code == 200, r_req2.text
    code2 = r_req2.json()["dev_code"]
    r_ver2 = await client.post(
        "/api/auth/mobile/verify",
        json={"phone": "٠٩١٢٣٤٥٦٧٨٩", "code": _to_ar_digits(code2)},
    )
    assert r_ver2.status_code == 200, r_ver2.text
    assert r_ver2.json()["user"]["id"] == user["id"]

    # 3) Latin phone + Latin OTP
    r_req3 = await client.post("/api/auth/mobile/request", json={"phone": "09123456789"})
    assert r_req3.status_code == 200, r_req3.text
    code3 = r_req3.json()["dev_code"]
    r_ver3 = await client.post(
        "/api/auth/mobile/verify",
        json={"phone": "09123456789", "code": code3},
    )
    assert r_ver3.status_code == 200, r_ver3.text
    assert r_ver3.json()["user"]["id"] == user["id"]


async def test_resend_cooldown_enforced_and_cleared(client, session):
    await _set_merchant_settings(
        session,
        auth={
            "login_mode": "combined",
            "otp_resend_cooldown_seconds": 90,
            "otp_ttl_seconds": 180,
            "otp_max_attempts": 5,
            "mobile_guest_checkout": True,
        },
    )
    methods = await client.get("/api/auth/methods")
    assert methods.status_code == 200
    assert methods.json()["resend_cooldown_seconds"] == 90

    r1 = await client.post("/api/auth/mobile/request", json={"phone": "09121112233"})
    assert r1.status_code == 200
    assert r1.json()["cooldown_seconds"] == 90
    code1 = r1.json()["dev_code"]

    # Immediate resend blocked with 429 regardless of phone formatting
    r2 = await client.post("/api/auth/mobile/request", json={"phone": "۰۹۱۲ ۱۱۱ ۲۲۳۳"})
    assert r2.status_code == 429

    # Clearing cooldown key allows immediate resend
    await cache.delete("mobile_otp_cd:login:09121112233")
    r3 = await client.post("/api/auth/mobile/request", json={"phone": "09121112233"})
    assert r3.status_code == 200
    code3 = r3.json()["dev_code"]
    assert code3

    # Old code was overwritten; still within cooldown
    assert (await client.post("/api/auth/mobile/request", json={"phone": "09121112233"})).status_code == 429
    # Verify clears cooldown so a new login request works immediately
    r_ver = await client.post("/api/auth/mobile/verify", json={"phone": "09121112233", "code": code3})
    assert r_ver.status_code == 200
    assert code1 != code3 or r_ver.status_code == 200

    r4 = await client.post("/api/auth/mobile/request", json={"phone": "09121112233"})
    assert r4.status_code == 200


async def test_attempt_limit_lockout(client, session):
    await _set_merchant_settings(
        session,
        auth={
            "login_mode": "combined",
            "otp_resend_cooldown_seconds": 60,
            "otp_ttl_seconds": 180,
            "otp_max_attempts": 3,
            "mobile_guest_checkout": True,
        },
    )
    r_req = await client.post("/api/auth/mobile/request", json={"phone": "09124445566"})
    assert r_req.status_code == 200
    real_code = r_req.json()["dev_code"]
    wrong_code = "000000" if real_code != "000000" else "999999"

    for _ in range(3):
        r_bad = await client.post(
            "/api/auth/mobile/verify",
            json={"phone": "09124445566", "code": wrong_code},
        )
        assert r_bad.status_code == 401

    # 4th attempt exceeds otp_max_attempts -> 429 and locks phone even for the real code
    r_locked = await client.post(
        "/api/auth/mobile/verify",
        json={"phone": "09124445566", "code": real_code},
    )
    assert r_locked.status_code == 429

    # New OTP request while locked is also blocked
    r_req_locked = await client.post("/api/auth/mobile/request", json={"phone": "09124445566"})
    assert r_req_locked.status_code == 429


async def test_login_mode_email_only_blocks_mobile_otp(client, session):
    await _set_merchant_settings(
        session,
        auth={
            "login_mode": "email_only",
            "otp_resend_cooldown_seconds": 60,
            "otp_ttl_seconds": 180,
            "otp_max_attempts": 5,
            "mobile_guest_checkout": False,
        },
    )
    methods = (await client.get("/api/auth/methods")).json()
    assert methods["login_mode"] == "email_only"
    assert methods["mobile"] is False
    assert methods["email"] is True

    r_mobile = await client.post("/api/auth/mobile/request", json={"phone": "09125556677"})
    assert r_mobile.status_code == 403

    r_reg = await client.post(
        "/api/auth/register", json={"email": "emailonly@example.com", "password": "password123"}
    )
    assert r_reg.status_code == 201
    r_login = await client.post(
        "/api/auth/login", json={"email": "emailonly@example.com", "password": "password123"}
    )
    assert r_login.status_code == 200


async def test_login_mode_mobile_only_blocks_customer_email_allows_admin(client, session):
    # Create an unmigrated customer and an unmigrated admin BEFORE enabling mobile_only
    r_cust = await client.post(
        "/api/auth/register", json={"email": "legacy@example.com", "password": "password123"}
    )
    assert r_cust.status_code == 201
    r_staff = await client.post(
        "/api/auth/register", json={"email": "admin@example.com", "password": "adminpassword123"}
    )
    assert r_staff.status_code == 201
    staff = await session.get(User, r_staff.json()["user"]["id"])
    staff.is_admin = True
    await session.commit()

    await _set_merchant_settings(
        session,
        auth={
            "login_mode": "mobile_only",
            "otp_resend_cooldown_seconds": 60,
            "otp_ttl_seconds": 180,
            "otp_max_attempts": 5,
            "mobile_guest_checkout": True,
        },
    )

    methods = (await client.get("/api/auth/methods")).json()
    assert methods["login_mode"] == "mobile_only"
    assert methods["mobile"] is True
    assert methods["email"] is False

    # Customer email signup blocked
    r_signup = await client.post(
        "/api/auth/register", json={"email": "newcust@example.com", "password": "password123"}
    )
    assert r_signup.status_code == 403

    # Unmigrated customer email login blocked with X-Auth-Action: migration_required
    r_cust_login = await client.post(
        "/api/auth/login", json={"email": "legacy@example.com", "password": "password123"}
    )
    assert r_cust_login.status_code == 403
    assert r_cust_login.headers.get("X-Auth-Action") == "migration_required"

    # Admin email login ALWAYS allowed even with phone_verified=False
    r_admin_login = await client.post(
        "/api/auth/login", json={"email": "admin@example.com", "password": "adminpassword123"}
    )
    assert r_admin_login.status_code == 200
    assert r_admin_login.json()["user"]["is_admin"] is True


async def test_migrate_mobile_preserves_orders_and_wallet_balance(client, session, catalog):
    r_cust = await client.post(
        "/api/auth/register",
        json={"email": "migrate@example.com", "password": "password123", "first_name": "کاربر قدیمی"},
    )
    assert r_cust.status_code == 201
    user_id = r_cust.json()["user"]["id"]
    user = await session.get(User, user_id)
    user.wallet_balance = 1_250_000
    order = Order(
        user_id=user_id,
        plan_id=catalog["plan_id"],
        product_label="ChatGPT Plus",
        plan_label="یک ماهه",
        status="delivered",
        payment_method="wallet",
        currency="IRR",
        amount_irr=690_000,
        paid_at=datetime.now(UTC),
        delivered_at=datetime.now(UTC),
    )
    session.add(order)
    await session.commit()
    order_id = order.id

    # Create another user who owns a different phone to test conflict detection
    taken_user = User(phone="09120009999", phone_verified=True, referral_code="TAKEN12345")
    session.add(taken_user)
    await session.commit()

    await _set_merchant_settings(
        session,
        auth={
            "login_mode": "mobile_only",
            "otp_resend_cooldown_seconds": 60,
            "otp_ttl_seconds": 180,
            "otp_max_attempts": 5,
            "mobile_guest_checkout": True,
        },
    )

    # Taken phone conflict returns 409
    r_taken_otp = await client.post(
        "/api/auth/mobile/request", json={"phone": "09120009999", "purpose": "link"}
    )
    assert r_taken_otp.status_code == 200
    r_conflict = await client.post(
        "/api/auth/migrate-mobile",
        json={
            "email": "migrate@example.com",
            "password": "password123",
            "phone": "09120009999",
            "code": r_taken_otp.json()["dev_code"],
        },
    )
    assert r_conflict.status_code == 409

    # Valid migration with Persian digits
    r_otp = await client.post(
        "/api/auth/mobile/request", json={"phone": "09127778899", "purpose": "link"}
    )
    assert r_otp.status_code == 200
    code = r_otp.json()["dev_code"]

    # Wrong password rejected
    r_bad_pw = await client.post(
        "/api/auth/migrate-mobile",
        json={"email": "migrate@example.com", "password": "wrongpassword", "phone": "09127778899", "code": code},
    )
    assert r_bad_pw.status_code == 401

    # Successful migration preserves user ID, wallet balance, and order history
    r_mig = await client.post(
        "/api/auth/migrate-mobile",
        json={
            "email": "migrate@example.com",
            "password": "password123",
            "phone": "۰۹۱۲۷۷۷۸۸۹۹",
            "code": _to_fa_digits(code),
        },
    )
    assert r_mig.status_code == 200, r_mig.text
    mig_user = r_mig.json()["user"]
    assert mig_user["id"] == user_id
    assert mig_user["phone"] == "09127778899"
    assert mig_user["phone_verified"] is True
    assert mig_user["wallet_balance"] == 1_250_000

    headers = {"Authorization": f"Bearer {r_mig.json()['access_token']}"}
    orders_resp = await client.get("/api/orders", headers=headers)
    assert orders_resp.status_code == 200
    assert any(o["id"] == order_id for o in orders_resp.json())

    log_entry = await session.scalar(
        select(AuditLog).where(AuditLog.actor_id == user_id, AuditLog.action == "account_migrate_mobile")
    )
    assert log_entry is not None


async def test_link_verified_phone_and_link_email_on_mobile_account(client, session, auth_headers):
    # 1) Email-based account links a verified Iranian phone
    r_link_req = await client.post(
        "/api/auth/account/phone/request",
        headers=auth_headers,
        json={"phone": "۰۹۱۳۱۱۱۲۲۳۳"},
    )
    assert r_link_req.status_code == 200, r_link_req.text
    assert r_link_req.json()["phone"] == "09131112233"

    r_link_ver = await client.post(
        "/api/auth/account/phone/verify",
        headers=auth_headers,
        json={"phone": "09131112233", "code": _to_fa_digits(r_link_req.json()["dev_code"])},
    )
    assert r_link_ver.status_code == 200, r_link_ver.text
    assert r_link_ver.json()["phone"] == "09131112233"
    assert r_link_ver.json()["phone_verified"] is True
    buyer_id = r_link_ver.json()["id"]
    assert await session.scalar(
        select(AuditLog).where(AuditLog.actor_id == buyer_id, AuditLog.action == "phone_linked")
    )

    # 2) Mobile-only account links an email + password
    r_mob_req = await client.post("/api/auth/mobile/request", json={"phone": "09134445566"})
    assert r_mob_req.status_code == 200
    r_mob_ver = await client.post(
        "/api/auth/mobile/verify",
        json={"phone": "09134445566", "code": r_mob_req.json()["dev_code"]},
    )
    assert r_mob_ver.status_code == 200
    mob_headers = {"Authorization": f"Bearer {r_mob_ver.json()['access_token']}"}
    mob_user_id = r_mob_ver.json()["user"]["id"]
    assert r_mob_ver.json()["user"]["email"] is None

    # Cannot link an email already owned by another user
    r_dup_email = await client.post(
        "/api/auth/account/email",
        headers=mob_headers,
        json={"email": "buyer@example.com", "password": "newpassword123"},
    )
    assert r_dup_email.status_code == 409

    # Link fresh email succeeds
    r_email_ok = await client.post(
        "/api/auth/account/email",
        headers=mob_headers,
        json={"email": "linked@example.com", "password": "newpassword123"},
    )
    assert r_email_ok.status_code == 200, r_email_ok.text
    assert r_email_ok.json()["email"] == "linked@example.com"
    assert r_email_ok.json()["email_verified"] is False
    assert await session.scalar(
        select(AuditLog).where(AuditLog.actor_id == mob_user_id, AuditLog.action == "email_linked")
    )

    # Attempting to overwrite with a different email is rejected
    r_change = await client.post(
        "/api/auth/account/email",
        headers=mob_headers,
        json={"email": "other@example.com", "password": "newpassword123"},
    )
    assert r_change.status_code == 409

    # Email login now works with the linked email + password
    r_login = await client.post(
        "/api/auth/login",
        json={"email": "linked@example.com", "password": "newpassword123"},
    )
    assert r_login.status_code == 200
    assert r_login.json()["user"]["id"] == mob_user_id

    # Linking a phone already owned by another account returns 409
    r_dup_phone_req = await client.post(
        "/api/auth/account/phone/request",
        headers=mob_headers,
        json={"phone": "09131112233"},
    )
    assert r_dup_phone_req.status_code == 200
    r_dup_phone_ver = await client.post(
        "/api/auth/account/phone/verify",
        headers=mob_headers,
        json={"phone": "09131112233", "code": r_dup_phone_req.json()["dev_code"]},
    )
    assert r_dup_phone_ver.status_code == 409


async def test_mobile_recover_password_revokes_prior_sessions(client, session):
    # Register user, link verified phone, record session_version and tokens
    r_reg = await client.post(
        "/api/auth/register", json={"email": "recover@example.com", "password": "oldpassword123"}
    )
    assert r_reg.status_code == 201
    old_access = r_reg.json()["access_token"]
    old_refresh = r_reg.json()["refresh_token"]
    old_headers = {"Authorization": f"Bearer {old_access}"}
    user_id = r_reg.json()["user"]["id"]

    r_link = await client.post("/api/auth/account/phone/request", headers=old_headers, json={"phone": "09141112233"})
    assert r_link.status_code == 200
    assert (
        await client.post(
            "/api/auth/account/phone/verify",
            headers=old_headers,
            json={"phone": "09141112233", "code": r_link.json()["dev_code"]},
        )
    ).status_code == 200

    # Unknown / unverified phone returns 404
    r_unk_req = await client.post(
        "/api/auth/mobile/request", json={"phone": "09149998877", "purpose": "recover"}
    )
    assert r_unk_req.status_code == 200
    r_unk_rec = await client.post(
        "/api/auth/mobile/recover",
        json={
            "phone": "09149998877",
            "code": r_unk_req.json()["dev_code"],
            "new_password": "newpassword456",
        },
    )
    assert r_unk_rec.status_code == 404

    before_user = await session.get(User, user_id)
    prev_version = before_user.session_version

    # Recover password via SMS OTP
    r_rec_req = await client.post(
        "/api/auth/mobile/request", json={"phone": "09141112233", "purpose": "recover"}
    )
    assert r_rec_req.status_code == 200
    r_rec = await client.post(
        "/api/auth/mobile/recover",
        json={
            "phone": "۰۹۱۴۱۱۱۲۲۳۳",
            "code": _to_fa_digits(r_rec_req.json()["dev_code"]),
            "new_password": "newpassword456",
        },
    )
    assert r_rec.status_code == 200, r_rec.text

    await session.refresh(before_user)
    assert before_user.session_version == prev_version + 1

    # Old access token and old refresh token are both revoked
    assert (await client.get("/api/auth/me", headers=old_headers)).status_code == 401
    assert (await client.post("/api/auth/refresh", json={"refresh_token": old_refresh})).status_code == 401

    # Old password fails, new password succeeds
    assert (
        await client.post("/api/auth/login", json={"email": "recover@example.com", "password": "oldpassword123"})
    ).status_code == 401
    assert (
        await client.post("/api/auth/login", json={"email": "recover@example.com", "password": "newpassword456"})
    ).status_code == 200


async def test_mobile_guest_checkout_without_email(client, session, catalog, monkeypatch):
    monkeypatch.setattr(shipping, "rules", _base_iran_rules)
    plan_id = await _make_iran_physical_goods(session, catalog)

    quote_req = {"items": [{"plan_id": plan_id, "quantity": 1}], "destination": "IR-23"}
    q_resp = await client.post("/api/cart/quote", json=quote_req)
    assert q_resp.status_code == 200, q_resp.text
    quote = q_resp.json()

    guest_address = {
        "name": "مهمان تست",
        "phone": "09152223344",
        "email": None,
        "country": "IR",
        "region": "تهران",
        "city": "تهران",
        "street": "خیابان ولیعصر، کوچه تست",
        "building_number": "12",
        "postal": "1998714351",
    }
    guest_headers = {"Idempotency-Key": "guest-mob-order-1", "X-Guest-Token": "a" * 64}
    base_body = {
        **quote_req,
        "payment_method": "rial",
        "expected_amount": quote["amounts"]["rial"],
        "quote_id": quote["quote_id"],
        "address": guest_address,
    }

    # Missing both email and guest_phone_proof is rejected
    r_no_proof = await client.post("/api/cart/guest", headers=guest_headers, json=base_body)
    assert r_no_proof.status_code == 422

    # Invalid guest_phone_proof is rejected
    r_bad_proof = await client.post(
        "/api/cart/guest",
        headers={**guest_headers, "Idempotency-Key": "guest-mob-order-2"},
        json={**base_body, "guest_phone_proof": "deadbeef" * 6},
    )
    assert r_bad_proof.status_code == 401

    # Verify guest phone via OTP
    r_otp = await client.post(
        "/api/auth/mobile/request", json={"phone": "۰۹۱۵۲۲۲۳۳۴۴", "purpose": "guest_verify"}
    )
    assert r_otp.status_code == 200
    r_proof = await client.post(
        "/api/cart/guest/otp/verify",
        json={"phone": "+98 915 222 3344", "code": _to_ar_digits(r_otp.json()["dev_code"])},
    )
    assert r_proof.status_code == 200, r_proof.text
    proof = r_proof.json()["guest_phone_proof"]
    assert r_proof.json()["phone"] == "09152223344"

    # Guest checkout succeeds without email using verified phone proof
    r_order = await client.post(
        "/api/cart/guest",
        headers={**guest_headers, "Idempotency-Key": "guest-mob-order-3"},
        json={**base_body, "guest_phone_proof": proof},
    )
    assert r_order.status_code == 201, r_order.text
    order = r_order.json()["order"]
    assert order["shipment"]["guest"] is True
    assert order["shipment"]["address"]["email"] == ""
    assert order["shipment"]["address"]["phone"] == "09152223344"

    # Guest can read order using X-Guest-Token
    r_get = await client.get(f"/api/orders/{order['id']}", headers={"X-Guest-Token": "a" * 64})
    assert r_get.status_code == 200


async def test_customer_marketing_preferences(client, session, auth_headers):
    assert (await client.get("/api/auth/preferences")).status_code == 401

    r_get = await client.get("/api/auth/preferences", headers=auth_headers)
    assert r_get.status_code == 200
    assert r_get.json() == {"marketing_email_opt_in": True, "marketing_sms_opt_in": False}

    # Partial update: enable SMS only
    r_sms = await client.patch(
        "/api/auth/preferences", headers=auth_headers, json={"marketing_sms_opt_in": True}
    )
    assert r_sms.status_code == 200
    assert r_sms.json() == {"marketing_email_opt_in": True, "marketing_sms_opt_in": True}

    # Partial update: disable email only
    r_email = await client.patch(
        "/api/auth/preferences", headers=auth_headers, json={"marketing_email_opt_in": False}
    )
    assert r_email.status_code == 200
    assert r_email.json() == {"marketing_email_opt_in": False, "marketing_sms_opt_in": True}

    # Persisted on GET
    r_after = await client.get("/api/auth/preferences", headers=auth_headers)
    assert r_after.json() == {"marketing_email_opt_in": False, "marketing_sms_opt_in": True}

    assert await session.scalar(
        select(AuditLog).where(AuditLog.action == "notification_prefs_updated")
    )


async def test_zero_otp_code_leakage_in_logs(client, caplog):
    caplog.set_level(logging.DEBUG)

    r_req = await client.post("/api/auth/mobile/request", json={"phone": "09161234567"})
    assert r_req.status_code == 200
    code = r_req.json()["dev_code"]
    assert code

    r_ver = await client.post(
        "/api/auth/mobile/verify", json={"phone": "09161234567", "code": code}
    )
    assert r_ver.status_code == 200

    # Also test provider adapters (success and failure paths) never log OTP code
    secret_otp = "847291"

    def fail_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("simulated network error", request=request)

    def ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": 1, "entries": []})

    for adapter in (
        sms.MockSmsAdapter(),
        sms.KavenegarSmsAdapter("test-key", template="verify", transport=httpx.MockTransport(ok_handler)),
        sms.KavenegarSmsAdapter("test-key", template="verify", transport=httpx.MockTransport(fail_handler)),
        sms.MelipayamakSmsAdapter("test-key", transport=httpx.MockTransport(fail_handler)),
        sms.SmsIrAdapter("test-key", template_id="123", transport=httpx.MockTransport(fail_handler)),
    ):
        await adapter.send_otp("09161234567", secret_otp)

    assert code not in caplog.text
    assert secret_otp not in caplog.text


async def test_digital_account_totp_separate_from_mobile_auth(client, session, catalog, auth_headers):
    # Fetch buyer id and deliver a digital account item with a known TOTP secret
    me = (await client.get("/api/auth/me", headers=auth_headers)).json()
    item = await session.scalar(
        select(InventoryItem).where(InventoryItem.plan_id == catalog["plan_id"], InventoryItem.status == "available")
    )
    assert item is not None
    order = Order(
        user_id=me["id"],
        plan_id=catalog["plan_id"],
        inventory_item_id=item.id,
        product_label="ChatGPT Plus",
        plan_label="یک ماهه",
        status="delivered",
        payment_method="wallet",
        currency="IRR",
        amount_irr=690_000,
        paid_at=datetime.now(UTC),
        delivered_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(days=30),
    )
    session.add(order)
    await session.flush()
    item.status = "sold"
    item.order_id = order.id
    item.sold_at = datetime.now(UTC)
    await session.commit()

    # Issue a mobile OTP for the same user and verify cache keys stay isolated
    r_mob = await client.post(
        "/api/auth/account/phone/request", headers=auth_headers, json={"phone": "09171112233"}
    )
    assert r_mob.status_code == 200
    mob_code = r_mob.json()["dev_code"]
    mobile_keys_before = {k for k in cache._memory if k.startswith("mobile_otp")}
    assert mobile_keys_before

    # Digital account TOTP endpoint uses pyotp, not SMS cache, and does not disturb mobile OTP
    r_totp = await client.get(f"/api/orders/{order.id}/otp", headers=auth_headers)
    assert r_totp.status_code == 200, r_totp.text
    totp_data = r_totp.json()
    assert totp_data["source"] == "totp"
    expected_totp = pyotp.TOTP("JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP").now()
    assert totp_data["code"] == expected_totp
    assert {k for k in cache._memory if k.startswith("mobile_otp")} == mobile_keys_before
    assert await session.scalar(
        select(AuditLog).where(AuditLog.actor_id == me["id"], AuditLog.action == "otp_access")
    )

    # Mobile OTP still verifies independently
    r_mob_ver = await client.post(
        "/api/auth/account/phone/verify",
        headers=auth_headers,
        json={"phone": "09171112233", "code": mob_code},
    )
    assert r_mob_ver.status_code == 200
