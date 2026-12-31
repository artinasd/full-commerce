from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models import CustomerNote, Notification, StaffInvitation, User
from app.services import notifications, vault
from tests.test_shipping import ADDRESS, GUEST, goods, intent  # noqa: F401

LOGIN = {"email": "analyst@example.com", "password": "another-password"}


@pytest.fixture
async def owner(client, session):
    result = await client.post(
        "/api/auth/register", json={"email": "owner@example.com", "password": "super-secret"}
    )
    user = await session.get(User, result.json()["user"]["id"])
    user.is_admin = True
    await session.commit()
    return {"Authorization": "Bearer " + result.json()["access_token"]}


async def staff_login(client, owner, role="analyst"):
    response = await client.post(
        "/api/admin/staff/invitations", headers=owner, json={"role": role, "email": LOGIN["email"]}
    )
    assert response.status_code == 200, response.text
    token = response.json()["path"].split("#")[1]
    form = {"token": token, "password": LOGIN["password"], "first_name": "کارشناس"}
    activated = await client.post("/api/staff/activate", json=form)
    assert activated.status_code == 200, activated.text
    assert (await client.post("/api/staff/activate", json=form)).status_code == 400
    result = await client.post("/api/auth/login", json=LOGIN)
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["access_token"]}, result.json()


async def test_staff_permissions_invalidation_and_owner_safety(client, owner):
    root = (await client.get("/api/auth/me", headers=owner)).json()
    assert root["is_admin"] and "staff" in root["permissions"]
    headers, signed = await staff_login(client, owner)
    assert signed["user"]["permissions"] == ["analytics", "dashboard", "exports"]
    uid = signed["user"]["id"]
    assert (await client.get("/api/admin/stats", headers=headers)).status_code == 200
    for route in [
        "staff",
        "staff/audit",
        "users",
        "customers",
        "orders",
        "inventory",
        "products",
        "catalog",
        "tickets",
        "status",
        "audit-logs",
        "notifications",
        "posts",
        "promos",
    ]:
        assert (await client.get("/api/admin/" + route, headers=headers)).status_code in {403, 404}, route
    for target in [root["id"], uid]:
        response = await client.patch(
            f"/api/admin/users/{target}/status", headers=owner, json={"is_active": False}
        )
        assert response.status_code in {400, 403}
    for action in ["suspend", "role"]:
        response = await client.patch(
            "/api/admin/staff/" + root["id"], headers=owner, json={"action": action, "role": "manager"}
        )
        assert response.status_code == 403
    response = await client.patch("/api/admin/staff/" + uid, headers=owner, json={"action": "suspend"})
    assert response.status_code == 200
    assert (await client.post("/api/auth/login", json=LOGIN)).status_code == 403
    assert (
        await client.patch("/api/admin/staff/" + uid, headers=owner, json={"action": "activate"})
    ).is_success
    assert (await client.get("/api/auth/me", headers=headers)).status_code == 401
    rotated = await client.post("/api/auth/refresh", json={"refresh_token": signed["refresh_token"]})
    assert rotated.status_code == 401
    assert (await client.post("/api/auth/login", json=LOGIN)).is_success
    audit = await client.get("/api/admin/staff/audit?q=staff_suspend", headers=owner)
    assert audit.json()["items"][0]["target"] == uid


async def test_custom_permissions_and_sibling_invite_revocation(client, owner):
    path = "/api/admin/staff/roles"
    for perms in [["staff"], ["unknown"], ["customer_status"]]:
        assert (
            await client.put(path, headers=owner, json={"name": "Test", "permissions": perms})
        ).status_code == 422
    role = {"name": "آمار", "permissions": ["analytics"]}
    result = await client.put(path, headers=owner, json=role)
    rid = result.json()["id"]
    headers, signed = await staff_login(client, owner, rid)
    assert signed["user"]["permissions"] == ["analytics", "dashboard"]
    assert (await client.delete(path + "/" + rid, headers=owner)).status_code == 409
    invitation = await client.post(
        "/api/admin/staff/invitations", headers=owner, json={"role": rid, "email": "second@example.com"}
    )
    token = invitation.json()["path"].split("#")[1]
    response = await client.put(path, headers=owner, json={**role, "id": rid, "permissions": ["inventory"]})
    assert response.is_success
    assert (await client.get("/api/admin/analytics", headers=headers)).status_code == 401
    result = await client.post("/api/auth/login", json=LOGIN)
    assert result.json()["user"]["permissions"] == ["dashboard", "inventory"]
    form = {"token": token, "password": LOGIN["password"], "first_name": "کارشناس"}
    assert (await client.post("/api/staff/activate", json=form)).status_code == 400


async def test_expired_invite_and_email_sealing(client, owner, session, monkeypatch):
    monkeypatch.setattr(type(get_settings()), "email_enabled", property(lambda _: True))
    path = "/api/admin/staff/invitations"
    result = await client.post(
        path, headers=owner, json={"email_delivery": True, "role": "manager", "email": "a@example.com"}
    )
    assert not result.json()["path"]
    message = await session.scalar(select(Notification).where(Notification.kind == "staff_invite"))
    assert set(message.payload) == {"sealed"}
    payload = vault.decrypt_item(message.payload["sealed"])
    assert payload["url"] in notifications.render_email("staff_invite", payload)[1]
    invitation = await session.get(StaffInvitation, result.json()["id"])
    invitation.expires_at = datetime.now(UTC) - timedelta(hours=2)
    await session.commit()
    response = await client.post(
        "/api/staff/activate",
        json={"token": payload["url"].split("#")[1], "first_name": "Demo", "password": "password-1234"},
    )
    assert response.status_code == 400


async def test_profile_notes_tags_addresses_and_lifetime(client, owner, session, auth_headers, catalog):
    path = "/api/admin/customers"
    assert (await client.get(path, headers=auth_headers)).status_code == 403
    result = await client.get(path + "?segment=no_order", headers=owner)
    buyer = result.json()["items"][0]
    assert buyer["email"] == "buyer@example.com"
    uid = buyer["id"]
    record = path + "/" + uid
    assert (await client.patch(record, headers=owner, json={"email_verified": True})).status_code == 422
    body = {"tags": ["آبی", "آبی"], "note": "پیگیری ارسال"}
    assert (await client.patch(record, headers=owner, json=body)).is_success
    assert body["note"] not in (await session.scalar(select(CustomerNote))).encrypted_note
    add = await client.post(record + "/addresses", headers=owner, json=ADDRESS)
    assert add.status_code == 200, add.text
    assert ADDRESS["street"] not in (await session.get(User, uid)).encrypted_addresses
    assert (await client.get("/api/account/addresses", headers=auth_headers)).json() == add.json()
    assert not (await client.get("/api/account/addresses", headers=owner)).json()
    for _ in range(2):
        result = await client.post(
            "/api/orders",
            headers=auth_headers,
            json={"plan_id": catalog["plan_id"], "payment_method": "rial"},
        )
        await client.get("/api/payments/mock/" + result.json()["payment"]["id"] + "/pay")
    query = await client.get(path, headers=owner, params={"segment": "repeat", "tag": "آبی"})
    row = query.json()["items"][0]
    assert row["ltv"] == 1380000 and row["tags"] == ["آبی"]
    data = (await client.get(record, headers=owner)).json()
    assert data["notes"][0]["body"] == body["note"] and len(data["orders"]) == 2
    assert (
        await client.delete("/api/account/addresses/" + add.json()[0]["id"], headers=auth_headers)
    ).json() == []
    assert body["note"] not in (await client.get("/api/admin/audit-logs", headers=owner)).text


async def test_guest_profiles_are_never_combined_by_address(client, goods, auth_headers):  # noqa: F811
    admin, item = goods
    order = await client.post("/api/cart/guest", headers=GUEST, json=await intent(client, [item]))
    oid = order.json()["order"]["id"]
    response = await client.get("/api/admin/customers", params={"q": oid, "segment": "guest"}, headers=admin)
    row = response.json()["items"][0]
    assert row["guest"] and not row["email"]
    path = "/api/admin/customers/" + row["id"]
    detail = await client.get(path, headers=admin)
    assert detail.json()["orders"][0]["address"]["email"] == ADDRESS["email"]
    assert GUEST["X-Guest-Token"] not in detail.text
    assert (await client.post(path + "/addresses", headers=admin, json=ADDRESS)).status_code == 409
    assert (
        await client.patch(f"/api/admin/users/{row['id']}/status", headers=admin, json={"is_active": True})
    ).status_code == 404


async def test_payment_and_export_permissions_cover_legacy_routes(client, owner, auth_headers, catalog):
    headers, signed = await staff_login(client, owner, "fulfillment")
    pending = await client.post(
        "/api/orders", headers=auth_headers, json={"plan_id": catalog["plan_id"], "payment_method": "rial"}
    )
    order = pending.json()["order"]
    payment = pending.json()["payment"]
    oid = order["id"]
    visible = await client.get("/api/admin/orders", headers=headers)
    assert visible.is_success and visible.json()[0]["payments"] == []
    assert (await client.get("/api/orders/" + oid + "/invoice", headers=headers)).is_success
    assert (await client.get("/api/payments/" + payment["id"], headers=headers)).status_code == 404
    # Credentials keep the original buyer-only 400 contract for inaccessible orders.
    denied = await client.get("/api/orders/" + oid + "/credentials", headers=headers)
    assert denied.status_code == 400 and denied.json() == {"detail": "سفارش پیدا نشد"}
    assert (await client.get("/api/admin/operations/export", headers=headers)).status_code == 403
    assert (await client.get("/api/admin/imports/customers/export", headers=headers)).status_code == 403
    assert (
        await client.post(
            "/api/admin/orders/" + oid + "/lines/no/refund",
            headers=headers,
            json={"reason": "ثبت مرجوعی", "reference": "test"},
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/admin/inventory", headers=headers, json={"plan_id": catalog["plan_id"], "items": [{}]}
        )
    ).status_code == 403
    assert (await client.put("/api/admin/catalog/brands", headers=headers, json={})).status_code == 403
    abstract = await client.get("/api/payments/" + payment["id"], headers=owner)
    assert abstract.is_success and abstract.json()["payment_url"] is None and not abstract.json()["payload"]
    assert (
        await client.patch(
            "/api/admin/staff/" + signed["user"]["id"], headers=owner, json={"action": "revoke"}
        )
    ).is_success
    assert (await client.get("/api/admin/orders", headers=headers)).status_code == 401


async def test_disabled_modules_also_block_legacy_admin_endpoints(client, owner, catalog):
    path = "/api/admin/merchant/settings"
    settings = (await client.get(path, headers=owner)).json()["values"]
    result = await client.put(path, headers=owner, json={**settings, "imports": False, "analytics": False})
    assert result.is_success, result.text
    for route in ["stats", "analytics", "imports/customers/export"]:
        assert (await client.get("/api/admin/" + route, headers=owner)).status_code == 404
    response = await client.post(
        "/api/admin/inventory/import",
        headers=owner,
        json={"plan_id": catalog["plan_id"], "content": "email,password"},
    )
    assert response.status_code == 404
