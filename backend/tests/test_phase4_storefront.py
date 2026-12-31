import io
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_access_token
from app.core.store import load_store
from app.models import Category, Collection, Product, StorefrontDocument, User


@pytest.fixture
def phase4(monkeypatch, client):
    profile = load_store("retail")
    monkeypatch.setattr(type(get_settings()), "store", property(lambda _: profile))
    client.headers["x-store-profile"] = profile.id


async def staff(session, role="owner"):
    user = User(email=f"{role}@example.com", referral_code=role, is_admin=True, staff_role=role)
    session.add(user)
    await session.commit()
    token = create_access_token(user.id, is_admin=True, session_version=user.session_version)
    return {"Authorization": f"Bearer {token}"}


async def test_module_off(client):
    assert (await client.get("/api/storefront/pages")).status_code == 404
    assert (await client.get("/api/storefront/best-sellers")).status_code == 404


async def test_publication_schedule_revision_and_rollback(client, session, phase4):
    owner = await staff(session)
    endpoint = "/api/admin/storefront/pages/home"
    public = "/api/storefront/pages/home"

    async def write(version, action, title=None, **options):
        body = {"version": version, "action": action, **options}
        if title:
            body["content"] = {"title": title}
        return await client.put(endpoint, json=body, headers=owner)

    assert (await client.get(endpoint)).status_code == 401
    assert (await write(0, "draft", "پیش‌نویس")).status_code == 200
    assert (await client.get(public)).status_code == 404
    assert (await write(0, "publish", "درخواست قدیمی")).status_code == 409
    assert (await write(1, "publish", "صفحهٔ فعلی")).status_code == 200
    due = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    assert (await write(2, "schedule", "صفحهٔ بعدی", publish_at=due)).status_code == 200
    assert (await write(3, "draft", "کار در جریان")).status_code == 200
    assert (await client.get(public)).json()["title"] == "صفحهٔ فعلی"
    document = await session.get(StorefrontDocument, "home")
    document.publish_at = datetime.now(UTC) - timedelta(minutes=1)
    await session.commit()
    assert (await client.get(public)).json()["title"] == "صفحهٔ بعدی"
    rollback = await write(4, "restore", revision=2)
    assert rollback.json()["content"]["title"] == "صفحهٔ فعلی"
    assert rollback.json()["published"] == 3
    assert (await client.get(public)).json()["title"] == "صفحهٔ بعدی"
    assert (await write(5, "publish", "صفحهٔ فعلی")).status_code == 200
    assert (await client.get(public)).json()["title"] == "صفحهٔ فعلی"


async def test_media_theme_and_privacy(client, session, phase4):
    owner = await staff(session, "marketing")
    assert (await client.get("/api/storefront/best-sellers")).json() == []
    image = io.BytesIO()
    Image.new("RGB", (24, 16), "brown").save(image, format="PNG")
    save = await client.post("/api/admin/storefront/media", headers=owner,
                             data={"alt": "تصویر آزمایشی"}, files={"file": ("sample.png", image.getvalue())})
    assert save.status_code == 201, save.text
    uid = save.json()["id"]
    response = await client.get(f"/api/storefront/media/{uid}.webp")
    assert response.headers["content-type"] == "image/webp"
    assert response.content.startswith(b"RIFF")
    assert (await client.get("/api/storefront/media-text", params={"ids": uid})).json() == {uid: "تصویر آزمایشی"}
    endpoint = "/api/admin/storefront/pages/appearance"
    data = {"action": "publish", "version": 0, "content": {"appearance": {
        "theme": "mehr", "color_mode": "dark", "analytics": True,
        "header": [{"label": "محصولات", "href": "//example.test"}],
    }}}
    assert (await client.put(endpoint, json=data, headers=owner)).status_code == 422
    data["content"]["appearance"]["header"][0]["href"] = "/products"
    assert (await client.put(endpoint, json=data, headers=owner)).status_code == 200
    page = (await client.get("/api/storefront/pages/appearance")).json()
    assert page["appearance"]["theme"] == "mehr"
    metrics = "/api/storefront/metrics"
    for headers in ({}, {"x-storefront-consent": "yes", "sec-gpc": "1"}, {"x-storefront-consent": "yes"}):
        assert (await client.post(metrics, json={"area": "home"}, headers=headers)).status_code == 204
    summary = await client.get("/api/admin/storefront/metrics", headers=owner)
    assert summary.json()[0]["views"] == 1


async def test_slug_history_reserves_names_and_updates_rules(client, session, phase4):
    owner = await staff(session)
    category = Category(slug="apparel", name="پوشاک")
    collection = Collection(slug="featured", name="منتخب", rules={"category": "apparel"})
    session.add_all([category, collection, Product(slug="item-one", name="محصول")])
    await session.commit()
    endpoint = "/api/admin/storefront/urls/categories"
    result = await client.put(endpoint, headers=owner, json={"current": "apparel", "slug": "پوشاک"})
    assert result.status_code == 200, result.text
    assert result.json()["id"] == category.id
    assert (await client.get("/api/storefront/urls/categories/apparel")).json() == {"slug": "پوشاک"}
    renamed = await client.put(endpoint, headers=owner, json={"current": "پوشاک", "slug": "textiles"})
    assert renamed.status_code == 200
    assert (await client.get("/api/storefront/urls/categories/apparel")).json() == {"slug": "textiles"}
    await session.refresh(collection)
    assert collection.rules == {"category": "textiles"}
    historic = await client.put("/api/admin/storefront/urls/products", headers=owner,
                                json={"current": "item-one", "slug": "item-new"})
    assert historic.status_code == 200
    conflict = await client.post("/api/admin/products", headers=owner, json={"slug": "item-one", "name": "جدید"})
    assert conflict.status_code == 409
    assert (await session.scalar(select(Product).where(Product.slug == "item-new"))).id == historic.json()["id"]
