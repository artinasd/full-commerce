import io
import json

from PIL import Image
from sqlalchemy import select

from app.models import Product, User


async def test_gallery_transaction_and_visibility(client, catalog, auth_headers, session):
    product = await session.get(Product, catalog["product_id"])
    path = f"/api/admin/products/{product.id}/photos"
    product.is_active = False
    await session.commit()
    assert (await client.put(path, headers=auth_headers)).status_code == 403
    buyer = await session.scalar(select(User).where(User.email == "buyer@example.com"))
    buyer.is_admin = True
    await session.commit()

    async def save(revision, photos, data=None):
        return await client.put(
            path, headers=auth_headers, data={"gallery": json.dumps({"revision": revision, "photos": photos})},
            files={"files": ("test.png", data, "image/png")} if data else None,
        )

    image = io.BytesIO()
    Image.new("RGB", (1920, 960)).save(image, "PNG")
    result = await save(0, [{"alt": "Blue"}], image.getvalue())
    assert result.status_code == 200, result.text
    photo = result.json()[0]
    url = "/api/photos/" + photo["id"]
    assert (await client.get(url)).status_code == 404
    assert (await client.get(url, headers=auth_headers)).status_code == 200
    assert (await save(0, [])).status_code == 409
    assert (await save(1, [{}], b"bad")).status_code == 422
    assert (await save(1, [photo, photo])).status_code == 422
    product.is_active = True
    await session.commit()
    for query, width in [("", 1600), ("?small=true", 480)]:
        response = await client.get(url + query)
        assert response.headers["content-type"] == "image/webp"
        assert Image.open(io.BytesIO(response.content)).width == width
    assert (await client.get("/api/products")).json()[0]["photos"] == [photo]
    assert (await save(1, [])).json() == []
    assert (await client.get(url)).status_code == 404
