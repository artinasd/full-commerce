"""Exercise merchant boundaries independently of the web build."""

import pytest
from pydantic import ValidationError

from app.core.config import get_settings
from app.core.store import Store, load_store
from app.services.notifications import render_email


@pytest.fixture
def gadgets(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "store_profile", "gadgets")
    monkeypatch.setattr(settings, "frontend_url", settings.store.url)
    return settings.store


@pytest.mark.parametrize("name", ["../gadgets", "unknown-store", "", "a/b"])
def test_profile_selection_fails_closed(name):
    with pytest.raises(ValueError):
        load_store(name)


@pytest.mark.parametrize("invalid", [
    {"theme": "unknown"}, {"currency": "USD"}, {"providers": ["wallet"]}, {"providers": []},
    {"features": ["referrals"]}, {"features": ["ai"]}, {"features": ["unknown"]},
    {"direction": "rtl"}, {"timezone": "Moon/Station"}, {"logo": "//other/a.svg"},
    {"secret": "private"}, {"url": "http://example.org"},
])
def test_bad_public_options(gadgets, invalid):
    with pytest.raises(ValidationError):
        Store.model_validate({**gadgets.model_dump(), **invalid})


def test_generic_rtl_profile(gadgets):
    shop = Store.model_validate({
        **gadgets.model_dump(), "id": "test-fa", "locale": "fa-IR", "direction": "rtl",
        "currency": "IRR", "providers": ["rial", "wallet"], "features": ["referrals", "blog"],
    })
    assert not shop.classic and not shop.english
    assert "ai" not in shop.features


def test_recovery_mail_uses_shop_identity(gadgets):
    link = gadgets.url + "/reset-password?token=sample"
    subject, text, html = render_email("password_reset", {"reset_url": link})
    assert gadgets.name in subject and "Reset your password" in subject
    assert link in text and link in html
    assert gadgets.contact in html and 'dir="ltr"' in html
    assert "هوش کارت" not in subject + text + html


async def test_profile_endpoints(client, gadgets):
    profile = (await client.get("/api/store")).json()
    assert profile["id"] == gadgets.id and profile["providers"] == ["crypto"]
    assert set(profile) == set(Store.model_fields)
    wrong = await client.get("/api/products", headers={"X-Store-Profile": "hooshcard"})
    assert wrong.status_code == 409
    for path in [
        "wallet/methods", "wallet", "referral", "compare", "rates", "blog/posts", "bundles",
        "products/sample/landing", "orders/sample/otp", "admin/posts", "admin/promos",
    ]:
        assert (await client.get("/api/" + path)).status_code == 404, path
    for path in ["auth/telegram", "auth/mobile/request", "promos/validate", "wallet/topup"]:
        assert (await client.post("/api/" + path, json={})).status_code == 404, path


async def test_usdt_only_order(client, gadgets, catalog):
    signup = await client.post("/api/auth/register", json={
        "email": "customer@example.com", "password": "LocalTestOnly!123",
    })
    assert signup.status_code == 201 and not signup.json().get("welcome_promo_code")
    headers = {"Authorization": "Bearer " + signup.json()["access_token"]}
    product = (await client.get("/api/products/" + catalog["slug"])).json()
    assert product["plans"][0]["quote"]["amounts"] == {"crypto": 1290}
    order = {"plan_id": catalog["plan_id"], "payment_method": "crypto"}
    for change in [
        {"payment_method": "wallet"}, {"payment_method": "rial"}, {"promo_code": "WELCOME"},
        {"expected_amount": 1291},
    ]:
        response = await client.post("/api/orders", headers=headers, json={**order, **change})
        assert response.status_code == 400
    assert (await client.get("/api/orders", headers=headers)).json() == []
    response = await client.post("/api/orders", headers=headers, json=order)
    assert response.status_code == 201
    assert response.json()["payment"]["amount"] == 1290
    assert response.json()["order"]["currency"] == "USDT"
