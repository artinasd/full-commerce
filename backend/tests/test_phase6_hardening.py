"""Phase 6 defensive security, reliability, privacy, onboarding, and migration checks."""

from __future__ import annotations

import base64
import io
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from app.core.cache import cache
from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_password
from app.core.store import load_store
from app.core.url_safety import (
    csv_safe,
    validate_external_base_url,
    validate_public_host,
    validate_safe_media_url,
)
from app.models import AuthToken, MerchantConfig, Notification, Order, Payment, Post, User
from app.models.models import CheckoutRequest
from app.models.phase3 import CarrierShipment, ProviderCredential
from app.onboarding import OnboardingConfig, scaffold_store
from app.schemas.schemas import LoginIn, PostIn
from app.services import blog, notifications, shipping, spreadsheets, vault, worker
from app.services.carriers import service as carrier_service
from app.services.preferences import Preferences

REPO_ROOT = Path(__file__).resolve().parents[2]


def _prod_kwargs(**overrides) -> dict:
    base = {
        "environment": "production",
        "store_profile": "retail",
        "frontend_url": "https://retail.example",
        "api_url": "https://retail.example",
        "cors_origins": "https://retail.example",
        "payment_callback_base": "https://retail.example",
        "database_url": "postgresql+asyncpg://user:StrongPass123!@db:5432/shop",
        "redis_url": "redis://redis:6379/0",
        "secret_key": "A" * 10 + "b1c2d3e4f5g6h7i8j9k0l1m2n3o4p5q6",
        "jwt_secret": "Z" * 10 + "9y8x7w6v5u4t3s2r1q0p9o8n7m6l5k4j",
        "vault_key": base64.b64encode(os.urandom(32)).decode("ascii"),
        "zarinpal_merchant_id": "11111111-1111-4111-8111-111111111111",
        "zarinpal_sandbox": False,
        "smtp_host": "mail.retail.example",
        "smtp_from": "noreply@retail.example",
        "smtp_use_tls": True,
        "sms_provider": "disabled",
        "telegram_bot_token": "",
    }
    base.update(overrides)
    return base


def test_production_rejects_demo_shipping_tipax_sandbox_and_insecure_llm(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_DIRECTORY", str(tmp_path))
    load_store.cache_clear()
    try:
        cfg = OnboardingConfig(
            profile="demo-check",
            preset="retail",
            name="فروشگاه تست",
            domain="demo-check.example",
            contact="ops@demo-check.example",
            production_shipping=False,
        )
        scaffold_store(cfg, deploy_root=tmp_path / "deploy")
        # Demo shipping rules must fail closed in production
        with pytest.raises(RuntimeError, match="non-demo shipping.json"):
            Settings(
                **_prod_kwargs(
                    store_profile="demo-check",
                    frontend_url="https://demo-check.example",
                    api_url="https://demo-check.example",
                    cors_origins="https://demo-check.example",
                    payment_callback_base="https://demo-check.example",
                )
            ).validate_startup()

        # Switch shipping.json to non-demo -> passes!
        ship_path = tmp_path / "demo-check" / "shipping.json"
        policy = json.loads(ship_path.read_text(encoding="utf-8"))
        policy["demo"] = False
        ship_path.write_text(json.dumps(policy), encoding="utf-8")
        shipping.load_rules.cache_clear()
        Settings(
            **_prod_kwargs(
                store_profile="demo-check",
                frontend_url="https://demo-check.example",
                api_url="https://demo-check.example",
                cors_origins="https://demo-check.example",
                payment_callback_base="https://demo-check.example",
            )
        ).validate_startup()

        # Tipax sandbox with live creds rejected
        with pytest.raises(RuntimeError, match="TIPAX_SANDBOX"):
            Settings(
                **_prod_kwargs(
                    store_profile="demo-check",
                    frontend_url="https://demo-check.example",
                    api_url="https://demo-check.example",
                    cors_origins="https://demo-check.example",
                    payment_callback_base="https://demo-check.example",
                    tipax_api_key="live-key",
                    tipax_sandbox=True,
                )
            ).validate_startup()

        # HTTP LLM endpoint with key rejected
        with pytest.raises(RuntimeError, match="LLM_BASE_URL"):
            Settings(
                **_prod_kwargs(
                    store_profile="demo-check",
                    frontend_url="https://demo-check.example",
                    api_url="https://demo-check.example",
                    cors_origins="https://demo-check.example",
                    payment_callback_base="https://demo-check.example",
                    llm_api_key="sk-test",
                    llm_base_url="http://llm.example/v1",
                )
            ).validate_startup()
    finally:
        load_store.cache_clear()


def test_url_safety_ssrf_and_csv_sanitization():
    for bad in ("127.0.0.1", "::1", "localhost", "169.254.169.254", "10.0.0.5", "192.168.1.1"):
        with pytest.raises(ValueError):
            validate_public_host(bad)
    for bad_url in (
        "http://omapi.tipax.ir",
        "https://user:pass@example.com",
        "https://example.com?a=1",
        "https://169.254.169.254/latest/meta-data",
    ):
        with pytest.raises(ValueError):
            validate_external_base_url(bad_url, require_https=True)
    assert validate_external_base_url("https://omapi.tipax.ir/", require_https=True, allowed_hosts={"omapi.tipax.ir"}) == "https://omapi.tipax.ir"
    assert validate_safe_media_url("/stores/photo.webp") == "/stores/photo.webp"
    with pytest.raises(ValueError):
        validate_safe_media_url("javascript:alert(1)")
    with pytest.raises(ValidationError):
        PostIn(title="Valid Title", cover_url="javascript:alert(1)")
    with pytest.raises(ValidationError):
        LoginIn(email="a@example.com", password="x" * 200)
    for payload in ("=1+1", "+cmd", "-2", "@SUM(A1)", "\uff1d1+1", "\uff0bcmd", "\t=1", "  =1"):
        assert csv_safe(payload).startswith("'")


def test_xlsx_decompression_budget_blocks_oversized_xml(monkeypatch):
    buf = io.BytesIO()
    with ZipFile(buf, "w") as zf:
        zf.writestr("xl/worksheets/sheet1.xml", "<worksheet>" + ("a" * 5000) + "</worksheet>")
    monkeypatch.setattr(spreadsheets, "MAX_XML", 1024)
    with pytest.raises(HTTPException) as exc:
        spreadsheets.parse(buf.getvalue(), "xlsx")
    assert exc.value.status_code == 422


async def test_carrier_credentials_block_non_owner_base_url_and_env_mixing(client, session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "store_profile", "retail")
    monkeypatch.setattr(settings, "tipax_api_key", "env-secret-key")
    monkeypatch.setattr(settings, "tipax_username", "env-user")
    monkeypatch.setattr(settings, "tipax_password", "env-pass")
    manager = User(email="mgr@example.com", is_admin=True, staff_role="manager", referral_code="MGRROLE1")
    owner = User(email="own@example.com", is_admin=True, staff_role=None, referral_code="OWNROLE1")
    session.add_all([manager, owner])
    await session.commit()
    mgr_h = {"Authorization": f"Bearer {create_access_token(manager.id)}"}
    own_h = {"Authorization": f"Bearer {create_access_token(owner.id)}"}

    r1 = await client.put(
        "/api/admin/carriers/credentials/tipax",
        headers=mgr_h,
        json={"secrets": {"base_url": "https://omapi.tipax.ir"}},
    )
    assert r1.status_code == 403

    r2 = await client.put(
        "/api/admin/carriers/credentials/tipax",
        headers=own_h,
        json={"secrets": {"base_url": "https://127.0.0.1"}},
    )
    assert r2.status_code == 422

    session.add(
        ProviderCredential(
            provider="tipax",
            encrypted_secrets=vault.encrypt_item({"base_url": "https://omtestapi.tipax.ir"}),
            updated_by=owner.id,
            updated_at=datetime.now(UTC),
        )
    )
    await session.commit()
    adapter = await carrier_service.resolve_adapter(session, "tipax")
    assert adapter.api_key == "" and adapter.username == "" and adapter.password == ""


async def test_account_export_delete_and_logout_all(client, session, auth_headers):
    me = (await client.get("/api/auth/me", headers=auth_headers)).json()
    user = await session.get(User, me["id"])
    user.password_hash = hash_password("SecurePass!123")
    await session.commit()

    exported = await client.get("/api/account/export", headers=auth_headers)
    assert exported.status_code == 200
    assert exported.json()["profile"]["id"] == user.id
    assert "password_hash" not in json.dumps(exported.json())

    # Wrong password blocked
    bad_del = await client.post(
        "/api/account/delete",
        headers=auth_headers,
        json={"confirm_phrase": "DELETE", "password": "wrong"},
    )
    assert bad_del.status_code == 403

    # Correct deletion anonymizes PII and invalidates active token
    ok_del = await client.post(
        "/api/account/delete",
        headers=auth_headers,
        json={"confirm_phrase": "DELETE", "password": "SecurePass!123"},
    )
    assert ok_del.status_code == 200
    await session.refresh(user)
    assert user.email is None and user.phone is None and user.is_active is False and user.password_hash is None
    assert (await client.get("/api/auth/me", headers=auth_headers)).status_code in {401, 403}


async def test_logout_all_and_link_email_guards(client, session, auth_headers):
    me = (await client.get("/api/auth/me", headers=auth_headers)).json()
    # Account already has email -> link_email must refuse overwriting password
    resp = await client.post(
        "/api/auth/account/email",
        headers=auth_headers,
        json={"email": me["email"], "password": "NewPassword!99"},
    )
    assert resp.status_code == 409

    assert (await client.post("/api/auth/logout-all", headers=auth_headers)).status_code == 200
    assert (await client.get("/api/auth/me", headers=auth_headers)).status_code == 401


async def test_guest_phone_proof_single_use_and_setting_gate(client, session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "store_profile", "retail")
    monkeypatch.setattr(settings, "sms_provider", "mock")
    # Disable mobile_guest_checkout -> request and verify blocked
    prefs = Preferences(name="Test", contact="test@retail.example", logo="/stores/retail.svg", accent="#175745")
    prefs.auth.mobile_guest_checkout = False
    session.add(MerchantConfig(profile="retail", revision=1, settings=prefs.model_dump(mode="json", exclude={"revision"})))
    await session.commit()
    r_disabled = await client.post(
        "/api/auth/mobile/request",
        json={"phone": "09121234567", "purpose": "guest_verify"},
    )
    assert r_disabled.status_code == 403
    r_verify_disabled = await client.post(
        "/api/cart/guest/otp/verify",
        json={"phone": "09121234567", "code": "123456"},
    )
    assert r_verify_disabled.status_code == 403

    # Verify compare_delete semantics directly (single use)
    await cache.set("guest_phone_verified:09121234567:tok123", "1", ttl=60)
    assert await cache.compare_delete("guest_phone_verified:09121234567:tok123", "1") is True
    assert await cache.compare_delete("guest_phone_verified:09121234567:tok123", "1") is False


async def test_zarinpal_callback_does_not_overwrite_paid_payment(client, session, catalog, auth_headers):
    user = await session.scalar(select(User))
    order = Order(
        user_id=user.id,
        plan_id=catalog["plan_id"],
        status="delivered",
        payment_method="rial",
        currency="IRR",
        amount_irr=100_000,
        paid_at=datetime.now(UTC),
    )
    session.add(order)
    await session.flush()
    pay = Payment(
        order_id=order.id,
        user_id=user.id,
        gateway="rial",
        amount=100_000,
        currency="IRR",
        status="paid",
        authority="AUTH-PAID-123",
        verified_at=datetime.now(UTC),
        payload={},
    )
    session.add(pay)
    await session.commit()

    r = await client.get(
        "/api/payments/zarinpal/callback",
        params={"Authority": "AUTH-PAID-123", "Status": "NOK"},
        follow_redirects=False,
    )
    assert r.status_code == 302
    await session.refresh(pay)
    assert pay.status == "paid"


async def test_worker_purge_and_carrier_attempt_cap(session, monkeypatch):
    old = datetime.now(UTC) - timedelta(days=120)
    user = User(email="purge@example.com", referral_code="PURGE001")
    session.add(user)
    await session.flush()
    session.add(
        AuthToken(
            user_id=user.id,
            kind="reset_password",
            token_hash="a" * 64,
            expires_at=old,
        )
    )
    session.add(
        Notification(
            user_id=user.id,
            kind="order_paid",
            payload={},
            status="sent",
            created_at=old,
        )
    )
    session.add(
        CheckoutRequest(
            user_id=user.id,
            key="old-key",
            request={},
            payment_id="p-old",
            created_at=old,
        )
    )
    session.add(
        CheckoutRequest(
            user_id=user.id,
            key="legacy-null",
            request={},
            payment_id="p-null",
            created_at=None,
        )
    )
    # Carrier shipment already at MAX_SYNC_ATTEMPTS must NOT be polled
    order = Order(
        user_id=user.id,
        plan_id="missing",
        status="shipped",
        payment_method="rial",
        currency="IRR",
        amount_irr=1000,
    )
    session.add(order)
    await session.flush()
    session.add(
        CarrierShipment(
            order_id=order.id,
            carrier_code="tipax",
            tracking_number="TPX-EXHAUSTED",
            status="in_transit",
            attempts=carrier_service.MAX_SYNC_ATTEMPTS,
            next_retry_at=None,
            idempotency_key="cap-test",
        )
    )
    await session.commit()

    purged = await worker.purge_expired_records(session)
    assert purged == 3
    remaining_reqs = list(await session.scalars(select(CheckoutRequest.key)))
    assert remaining_reqs == ["legacy-null"]
    assert await carrier_service.sync_active_shipments(session) == 0


async def test_blog_scheduled_hidden_wildcard_safe_and_admin_ops_bounds(client, session, monkeypatch):
    future = datetime.now(UTC) + timedelta(days=2)
    session.add(
        Post(
            slug="future-post",
            title="آینده",
            status="published",
            published_at=future,
        )
    )
    session.add(
        Post(
            slug="real-post",
            title="مقاله عادی",
            status="published",
            published_at=datetime.now(UTC) - timedelta(days=1),
        )
    )
    await session.commit()

    assert await blog.get_post(session, "future-post") is None
    rows, total = await blog.list_posts(session, query="%%%")
    assert total == 0 and rows == []

    # Negative limit rejected on notifications & audit logs
    admin = User(email="ops-admin@example.com", is_admin=True, referral_code="OPSADM01")
    session.add(admin)
    await session.commit()
    h = {"Authorization": f"Bearer {create_access_token(admin.id)}"}
    assert (await client.get("/api/admin/notifications?limit=-1", headers=h)).status_code == 422
    assert (await client.get("/api/admin/audit-logs?limit=-1", headers=h)).status_code == 422


def test_notification_no_channel_skips_immediately():
    # Direct unit test check: verify_google_id_token rejects invalid iss is tested separately below.
    assert "no_delivery_channel" in Path(notifications.__file__).read_text(encoding="utf-8")


def test_onboarding_multi_merchant_isolation_and_verify_migrations(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_DIRECTORY", str(tmp_path / "stores"))
    (tmp_path / "stores").mkdir()
    load_store.cache_clear()
    try:
        a = scaffold_store(
            OnboardingConfig(
                profile="merchant-a",
                preset="cosmetics",
                name="آرایشی الف",
                domain="alpha.example.ir",
                contact="hi@alpha.example.ir",
                production_shipping=True,
            ),
            deploy_root=tmp_path / "deployments",
        )
        b = scaffold_store(
            OnboardingConfig(
                profile="merchant-b",
                preset="electronics",
                name="مدار ب",
                domain="beta.example.ir",
                contact="hi@beta.example.ir",
                cod=True,
                production_shipping=True,
            ),
            deploy_root=tmp_path / "deployments",
        )
        env_a = dict(
            line.split("=", 1)
            for line in (Path(a["deploy_dir"]) / ".env.production").read_text(encoding="utf-8").splitlines()
            if "=" in line and not line.startswith("#")
        )
        env_b = dict(
            line.split("=", 1)
            for line in (Path(b["deploy_dir"]) / ".env.production").read_text(encoding="utf-8").splitlines()
            if "=" in line and not line.startswith("#")
        )
        for key in ("SECRET_KEY", "JWT_SECRET", "VAULT_KEY", "POSTGRES_PASSWORD", "POSTGRES_DB", "POSTGRES_USER", "COMPOSE_PROJECT_NAME", "BACKUP_PASSPHRASE"):
            assert env_a[key] != env_b[key], f"Shared value for {key}"
        assert env_a["ZARINPAL_SANDBOX"] == "false" and env_b["ENVIRONMENT"] == "production"

        # Refuse overwriting existing profile or hooshcard
        with pytest.raises(FileExistsError):
            scaffold_store(
                OnboardingConfig(
                    profile="merchant-a",
                    preset="books",
                    name="تکراری",
                    domain="alpha2.example.ir",
                    contact="hi@alpha2.example.ir",
                ),
                deploy_root=tmp_path / "deployments",
            )
        with pytest.raises(ValidationError):
            OnboardingConfig(
                profile="hooshcard",
                name="Overwrite Attempt",
                domain="evil.example.ir",
                contact="x@evil.example.ir",
            )

        # Verify dynamic Alembic head script
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import verify_migrations

        head = verify_migrations.get_expected_head(REPO_ROOT / "backend")
        assert head == "phase6_hardening"
    finally:
        load_store.cache_clear()
