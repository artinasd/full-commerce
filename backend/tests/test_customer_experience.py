import io
import json

import pytest
from PIL import Image
from sqlalchemy import select

from app.core.config import get_settings
from app.models.models import (
    Category,
    InventoryItem,
    Order,
    OrderLine,
    Plan,
    Product,
    ProductCategory,
    User,
    utcnow,
)
from app.services.experience import FEATURE


@pytest.fixture
def phase4(monkeypatch):
    settings = get_settings()
    profile = settings.store.model_copy(update={"features": settings.store.features | {FEATURE}})
    monkeypatch.setattr(type(settings), "store", property(lambda _: profile))


async def register(client, email):
    reply = await client.post("/api/auth/register", json={
        "email": email, "password": "test-secret-123", "first_name": "کاربر",
    })
    assert reply.status_code == 201, reply.text
    return {"Authorization": f"Bearer {reply.json()['access_token']}"}


async def add_product(session, slug, *, available=True, active=True):
    product = Product(slug=slug, name=slug, is_active=active)
    session.add(product)
    await session.flush()
    plan = Plan(product_id=product.id, name="Monthly", price_irr=1000)
    session.add(plan)
    await session.flush()
    if available:
        session.add(InventoryItem(plan_id=plan.id, encrypted_payload="fixture"))
    await session.commit()
    return product, plan


async def test_experience_disabled(client):
    assert (await client.post("/api/experience/products", json={"product_ids": []})).status_code == 404


async def test_wishlist_visibility_and_account_ownership(client, catalog, auth_headers, session, phase4):
    hidden, _ = await add_product(session, "private-product", active=False)
    path = "/api/experience/wishlist"
    ids = {"product_ids": [catalog["product_id"], hidden.id, catalog["product_id"]]}
    results = await client.post("/api/experience/products", json=ids)
    assert [row["id"] for row in results.json()] == [catalog["product_id"]]
    assert (await client.get(path)).status_code == 401
    for _ in range(2):
        response = await client.post(path, json=ids, headers=auth_headers)
        assert [row["id"] for row in response.json()] == [catalog["product_id"]], response.text
    other = await register(client, "other@example.com")
    assert (await client.get(path, headers=other)).json() == []
    product_path = f"{path}/{catalog['product_id']}"
    assert (await client.get(product_path, headers=auth_headers)).json() == {"saved": True}
    assert (await client.delete(product_path, headers=other)).status_code == 204
    assert (await client.get(product_path, headers=auth_headers)).json() == {"saved": True}
    assert (await client.delete(product_path, headers=auth_headers)).status_code == 204
    assert (await client.get(product_path, headers=auth_headers)).json() == {"saved": False}


async def test_verified_photos_moderation_and_question(client, catalog, auth_headers, session, phase4):
    staff_headers = await register(client, "moderator@example.com")
    staff = await session.scalar(select(User).where(User.email == "moderator@example.com"))
    staff.is_admin = True
    await session.commit()
    route = f"/api/products/{catalog['slug']}/reviews"
    assert (await client.post(route, json={"rating": 5}, headers=auth_headers)).status_code == 403
    checkout = await client.post("/api/orders", json={
        "plan_id": catalog["plan_id"], "payment_method": "rial",
    }, headers=auth_headers)
    assert checkout.status_code == 201, checkout.text
    payment_id = checkout.json()["payment"]["id"]
    await client.get(f"/api/payments/mock/{payment_id}/pay", follow_redirects=False)
    assert (await client.get(route, headers=auth_headers)).json()["can_review"] is True
    with io.BytesIO() as data:
        Image.new("RGB", (4, 4), "red").save(data, format="PNG")
        res = await client.post(route + "/with-photos", data={"review": json.dumps({"rating": 5, "body": "Good"})},
                                files={"files": ("test.png", data.getvalue(), "image/png")}, headers=auth_headers)
    assert res.status_code == 200, res.text
    item = res.json()
    assert item["is_verified"] and item["status"] == "pending" and len(item["photo_ids"]) == 1
    photo = route + "/photos/" + item["photo_ids"][0]
    assert (await client.get(photo)).status_code == 404
    assert (await client.get(photo, headers=auth_headers)).headers["content-type"] == "image/webp"
    assert (await client.get(photo, headers=staff_headers)).status_code == 200
    assert (await client.get(route)).json()["summary"]["count"] == 0
    admin = "/api/admin/reviews/" + item["id"]
    assert (await client.put(admin + "/response", json={"response": "سپاس"}, headers=staff_headers)).status_code == 200
    assert (await client.post(admin + "/approve", headers=staff_headers)).status_code == 200
    data = (await client.get(route, params={"rating": 5, "verified": True, "with_photo": True})).json()
    assert data["items"][0]["merchant_response"] == "سپاس"
    assert data["summary"]["distribution"]["5"] == 1
    assert (await client.get(route, params={"rating": 4})).json()["items"] == []
    assert (await client.get(photo)).status_code == 200
    assert (await client.post(admin + "/hide", headers=staff_headers)).status_code == 200
    assert (await client.get(photo)).status_code == 404
    assert (await client.delete(route + "/mine", headers=auth_headers)).status_code == 200
    assert (await client.get(photo, headers=staff_headers)).status_code == 404

    qroute = f"/api/experience/products/{catalog['slug']}/questions"
    assert (await client.post(qroute, json={"question": "چه مدت اعتبار دارد؟"})).status_code == 401
    res = await client.post(qroute, json={"question": "چه مدت اعتبار دارد؟"}, headers=auth_headers)
    assert res.status_code == 201, res.text
    assert (await client.get(qroute)).json() == []
    qadmin = "/api/admin/experience/questions/" + res.json()["id"]
    assert (await client.put(qadmin, json={"status": "published", "answer": "یک ماه"}, headers=auth_headers)).status_code == 403
    assert (await client.put(qadmin, json={"status": "published"}, headers=staff_headers)).status_code == 422
    assert (await client.put(qadmin, json={"status": "published", "answer": "یک ماه"}, headers=staff_headers)).status_code == 200
    assert (await client.get(qroute)).json()[0]["answer"] == "یک ماه"


async def test_recommendations_require_actual_catalog_and_orders(client, catalog, auth_headers, session, phase4):
    await register(client, "other@example.com")
    staff_headers = await register(client, "catalog-marketing@example.com")
    users = list(await session.scalars(select(User).where(User.email.in_([
        "buyer@example.com", "other@example.com", "catalog-marketing@example.com",
    ]))))
    staff = next(user for user in users if user.email == "catalog-marketing@example.com")
    staff.is_admin = True
    staff.staff_role = "marketing"
    accessory, accessory_plan = await add_product(session, "accessory")
    alternate, _ = await add_product(session, "alternate")
    sold_out, _ = await add_product(session, "old-model", available=False)
    category = Category(name="AI", slug="ai")
    session.add(category)
    await session.flush()
    session.add_all(ProductCategory(product_id=key, category_id=category.id) for key in
                    (alternate.id, sold_out.id, catalog["product_id"]))
    await session.commit()
    staff_urls = "/api/admin/experience"
    options = await client.get(staff_urls + "/products", params={"ids": [accessory.id]}, headers=staff_headers)
    assert options.json() == [{"id": accessory.id, "slug": accessory.slug, "name": accessory.name}]
    changed = await client.put(staff_urls + "/relationships/" + catalog["product_id"],
                               json={"complementary": [accessory.id]}, headers=staff_headers)
    assert changed.status_code == 200, changed.text
    route = f"/api/experience/products/{catalog['slug']}/recommendations"
    reply = await client.get(route)
    assert reply.status_code == 200, reply.text
    groups = reply.json()
    assert [item["id"] for item in groups["related"]] == [alternate.id]
    assert [item["id"] for item in groups["complementary"]] == [accessory.id]
    assert groups["together"] == []

    buyers = [user for user in users if user.id != staff.id]
    for actor in buyers:
        order = Order(user_id=actor.id, plan_id=catalog["plan_id"], is_cart=True, status="paid", paid_at=utcnow())
        session.add(order)
        await session.flush()
        for position, plan_id in enumerate((catalog["plan_id"], accessory_plan.id, accessory_plan.id)):
            session.add(OrderLine(order_id=order.id, position=position, plan_id=plan_id, status="delivered",
                                  currency="IRR", amount=1000, amount_irr=1000, fulfillment="account"))
        await session.commit()
        if actor is buyers[0]:
            assert (await client.get(route)).json()["together"] == []
    assert [row["id"] for row in (await client.get(route)).json()["together"]] == [accessory.id]
    for line in await session.scalars(select(OrderLine).where(
        OrderLine.order_id == order.id, OrderLine.plan_id == accessory_plan.id,
    )):
        line.refunded_at = utcnow()
    await session.commit()
    assert (await client.get(route)).json()["together"] == []


async def test_stock_alerts_are_owner_scoped(client, auth_headers, session, phase4):
    other = await register(client, "other@example.com")
    product, plan = await add_product(session, "out-of-stock", available=False)
    response = await client.post(f"/api/products/{product.slug}/stock-alert",
                                 json={"plan_id": plan.id}, headers=auth_headers)
    assert response.status_code == 201, response.text
    path = "/api/experience/stock-alerts"
    stock_alert_id = response.json()["id"]
    assert (await client.get(path, headers=other)).json() == []
    assert (await client.delete(path + "/" + stock_alert_id, headers=other)).status_code == 204
    assert (await client.get(path, headers=auth_headers)).json()[0]["status"] == "pending"
    assert (await client.delete(path + "/" + stock_alert_id, headers=auth_headers)).status_code == 204
    assert (await client.get(path, headers=auth_headers)).json()[0]["status"] == "cancelled"
