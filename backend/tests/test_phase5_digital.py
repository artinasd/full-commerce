import io
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import update

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.core.store import load_store
from app.models import OrderLine, Plan, Product, User
from app.models.digital import DownloadTicket
from app.services import digital, digital_storage


@pytest.fixture
def digital_store(monkeypatch, tmp_path):
    profile = load_store("retail")
    store = profile.model_copy(update={
        "commerce": profile.commerce.model_copy(update={"industries": frozenset({"digital"})}),
    })
    monkeypatch.setattr(Settings, "store", property(lambda _: store))
    settings = get_settings()
    monkeypatch.setattr(settings, "digital_local_root", str(tmp_path / "objects"))
    monkeypatch.setattr(settings, "digital_stage_root", str(tmp_path / "stage"))
    return store


async def users(session):
    staff = User(email="phase5-staff@example.test", referral_code="D5STAFF", is_admin=True)
    buyer = User(email="phase5-buyer@example.test", referral_code="D5BUYER")
    stranger = User(email="phase5-stranger@example.test", referral_code="D5STRANGER")
    session.add_all((staff,buyer,stranger))
    await session.commit()
    return tuple({"Authorization": f"Bearer {create_access_token(user.id)}"} for user in (staff,buyer,stranger))


async def plan(session, kind):
    value = uuid4().hex[:8]
    product = Product(slug="digital-" + value, name="بستهٔ آموزشی " + value)
    session.add(product)
    await session.flush()
    variant = Plan(product_id=product.id, name="نسخه اصلی", fulfillment=kind, sku="DG-"+value,
                   price_irr=2_000_000, duration_days=60)
    session.add(variant)
    await session.commit()
    return variant


async def purchase(client, buyer, variant):
    items = {"items": [{"plan_id": variant.id, "quantity": 1}]}
    quote = await client.post("/api/cart/quote", json=items, headers=buyer)
    assert quote.status_code == 200, quote.text
    data = quote.json()
    order = await client.post("/api/cart/checkout",
        headers={**buyer, "Idempotency-Key":str(uuid4())}, json={
            **items, "quote_id":data["quote_id"], "expected_amount":data["amounts"]["rial"], "payment_method":"rial",
        })
    assert order.status_code == 201, order.text
    return order.json()


async def pay(client, receipt):
    response = await client.get(f"/api/payments/mock/{receipt['payment']['id']}/pay")
    assert response.status_code == 302, response.text


async def upload(client, staff, variant, label, content, *, verify_resume=False):
    base = "/api/admin/digital/uploads"
    response = await client.post(base, json={
        "filename":label, "plan_id":variant.id, "size_bytes":len(content),
    }, headers=staff)
    assert response.status_code == 201, response.text
    row = response.json()
    headers = {**staff,"Content-Type":"application/octet-stream"}
    path = base + "/" + row["id"]
    if verify_resume:
        assert (await client.post(path+"/finish", headers=staff)).status_code == 409
        assert (await client.patch(path+"?offset=1", headers=headers, content=content[:1])).status_code == 409
    position = 0
    while position < len(content):
        response = await client.patch(path+"?offset="+str(position), headers=headers,
                                      content=content[position:position + row["chunk_bytes"]])
        assert response.status_code == 200, response.text
        position = response.json()["offset_bytes"]
        if verify_resume:
            response = await client.get(path, headers=staff)
            assert response.json()["offset_bytes"] == position
    response = await client.post(path+"/finish", headers=staff)
    assert response.status_code == 200, response.text
    repeated = await client.post(path+"/finish", headers=staff)
    assert repeated.json() == response.json()
    return response.json()["id"]


async def test_resumable_multi_file_bundle_payment_and_refund(client, session, digital_store, monkeypatch):
    staff,buyer,stranger = await users(session)
    variant = await plan(session, "download")
    content = b"9876543210" * 550_000
    first = await upload(client, staff, variant, "راهنمای کار.bin", content, verify_resume=True)
    second = await upload(client, staff, variant, "references.txt", b"references")
    versions = f"/api/admin/digital/plans/{variant.id}/versions"
    published = await client.post(versions, headers=staff, json={
        "label": "نسخهٔ نخست", "file_ids": [first, second], "download_limit": 1,
    })
    assert published.status_code == 201, published.text
    receipt = await purchase(client, buyer, variant)
    order_id = receipt["order"]["id"]
    line_id = receipt["order"]["lines"][0]["id"]
    base = f"/api/orders/{order_id}/lines/{line_id}"
    assert (await client.get(base + "/downloads", headers=buyer)).status_code == 404
    await pay(client, receipt)
    published = await client.post(versions, headers=staff, json={"label":"نسخهٔ دوم", "file_ids":[second]})
    assert published.status_code == 201
    library = await client.get("/api/account/digital/library", headers=buyer)
    assert library.json()["items"][0]["line_id"] == line_id
    metadata = await client.get(base + "/downloads", headers=buyer)
    assert metadata.json()["version"] == "نسخهٔ نخست"
    assert [row["id"] for row in metadata.json()["files"]] == [first,second]
    assert (await client.get(base + "/downloads", headers=stranger)).status_code == 404
    grant = await client.post(base + "/downloads/" + first + "/ticket", headers=buyer)
    assert grant.status_code == 200, grant.text
    link = grant.json()["url"]
    assert (await client.get(link, headers=stranger)).status_code == 404
    invalid = await client.get(link, headers={**buyer, "range":"bytes=0-0,1-1"})
    assert invalid.status_code == 416
    partial = await client.get(link, headers={**buyer, "range":"bytes=8-20"})
    assert partial.status_code == 206 and partial.content == content[8:21]
    assert partial.headers["content-range"] == f"bytes 8-20/{len(content)}"
    entirety = await client.get(link, headers=buyer)
    assert entirety.content == content and entirety.headers["cache-control"] == "private, no-store"
    assert (await client.post(base + "/downloads/" + first + "/ticket", headers=buyer)).status_code == 429
    assert (await client.get(base + "/access", headers=buyer)).status_code == 429
    second_grant = await client.post(base + "/downloads/" + second + "/ticket", headers=buyer)
    assert second_grant.status_code == 200
    second_link = second_grant.json()["url"]
    await session.execute(update(DownloadTicket).where(
        DownloadTicket.digest == digital.ticket_digest(second_link.split("=")[-1]),
    ).values(expires_at=datetime.now(UTC) - timedelta(minutes=6)))
    await session.commit()
    assert (await client.get(second_link, headers=buyer)).status_code == 404
    today = datetime.now(ZoneInfo(digital_store.timezone)).date().isoformat()
    report = await client.get("/api/admin/digital/report", params={"start":today,"end":today}, headers=staff)
    assert report.status_code == 200, report.text
    assert report.json()["items"][0]["starts"] == 1
    assert (await client.get("/api/admin/digital/report", headers=buyer,
                             params={"start":today,"end":today})).status_code == 403
    disabled = digital_store.model_copy(update={
        "commerce": digital_store.commerce.model_copy(update={"industries":frozenset()}),
    })
    monkeypatch.setattr(Settings, "store", property(lambda _: disabled))
    assert (await client.get(versions, headers=staff)).status_code == 404
    assert (await client.get("/api/account/digital/library", headers=buyer)).status_code == 404
    assert len((await client.get(base + "/downloads", headers=buyer)).json()["files"]) == 2
    retained = await client.post(base + "/downloads/" + second + "/ticket", headers=buyer)
    assert retained.status_code == 200 and (
        await client.get(retained.json()["url"], headers=buyer)
    ).content == b"references"
    refund = await client.post(f"/api/admin/orders/{order_id}/lines/{line_id}/refund", headers=staff,
                               json={"reference":"digital-refund-01","reason":"تست بازپرداخت"})
    assert refund.status_code == 200, refund.text
    assert (await client.get(link, headers=buyer)).status_code == 404


async def test_legacy_migration_and_professional_controls_disabled(client, session, digital_store, monkeypatch):
    original = digital_store.model_copy(update={
        "commerce": digital_store.commerce.model_copy(update={"industries": frozenset()}),
    })
    monkeypatch.setattr(Settings, "store", property(lambda _: original))
    staff,buyer,_ = await users(session)
    variant = await plan(session, "download")
    upload_response = await client.post(f"/api/admin/plans/{variant.id}/asset", headers=staff,
                                        json={"filename":"legacy.txt","data":"dGVzdA=="})
    assert upload_response.status_code == 201, upload_response.text
    await session.refresh(variant)
    receipt = await purchase(client,buyer,variant)
    await pay(client,receipt)
    path = f"/api/orders/{receipt['order']['id']}/lines/{receipt['order']['lines'][0]['id']}/access"
    assert (await client.get(path,headers=buyer)).content == b"test"
    assert await digital.migrate_asset(session, variant.asset_id)
    assert not await digital.migrate_asset(session, variant.asset_id)
    migrated = await client.get(path, headers=buyer)
    assert migrated.content == b"test"
    assert migrated.headers["content-length"] == "4"
    assert (await client.get("/api/account/digital/library", headers=buyer)).status_code == 404
    assert (await client.post("/api/admin/digital/uploads", headers=staff, json={
        "filename":"standalone.txt","size_bytes":4,
    })).status_code == 404


async def test_gift_code_import_duplicates_and_access_expiration(client, session, digital_store):
    admin,buyer,_ = await users(session)
    variant = await plan(session, "license")
    policy = await client.put(f"/api/admin/digital/plans/{variant.id}/license-policy", headers=admin, json={
        "access_days":3,
    })
    assert policy.status_code == 200, policy.text
    base = "/api/admin/inventory"
    first = await client.post(base, headers=admin, json={
        "plan_id":variant.id, "items":[{"gift_code":" SAFE-GIFT-001 "}],
    })
    assert first.status_code == 201, first.text
    duplicate = await client.post(base, headers=admin, json={
        "plan_id":variant.id, "items":[{"license_key":"SAFE-GIFT-001"},{"license_key":"UNCOMMITTED"}],
    })
    assert duplicate.status_code == 409 and "SAFE-GIFT-001" not in duplicate.text
    receipt = await purchase(client,buyer,variant)
    await pay(client,receipt)
    order_id, line_id = receipt["order"]["id"], receipt["order"]["lines"][0]["id"]
    path = f"/api/orders/{order_id}/lines/{line_id}/access"
    response = await client.get(path,headers=buyer)
    assert response.json() == {"license_key":"SAFE-GIFT-001","kind":"gift_code"}
    line = await session.get(OrderLine,line_id)
    assert line.duration_days == 3 and line.expires_at is not None
    await session.execute(update(OrderLine).where(OrderLine.id==line_id).values(
        expires_at=datetime.now(UTC)-timedelta(days=1),
    ))
    await session.commit()
    assert (await client.get(path,headers=buyer)).status_code == 410


def test_s3_adapter_keeps_objects_private_and_requests_range(monkeypatch, tmp_path):
    pytest.importorskip("boto3")
    from app.models.digital import StoredFile

    class FakeS3:
        data = b""

        def upload_file(self, filename, bucket, key, *, ExtraArgs, Config):
            assert (bucket,key) == ("private-store","private/key")
            assert ExtraArgs == {"ContentType":"application/octet-stream"}
            assert Config.max_concurrency == 2
            self.data = Path(filename).read_bytes()

        def head_object(self, **args):
            return {"ContentLength":len(self.data)}

        def get_object(self, *, Bucket, Key, Range):
            assert Range == "bytes=1-2"
            return {"ContentLength":2, "Body":io.BytesIO(self.data[1:3])}

    fake = FakeS3()
    monkeypatch.setattr(digital_storage, "_s3", lambda key: (fake, "private-store", "private/key"))
    source = tmp_path / "sample"
    source.write_bytes(b"012345")
    target = StoredFile(backend="s3",object_key="key",size_bytes=6,filename="sample",content_type="text/plain")
    digital_storage.write_file(target,source)
    with digital_storage._open(target,1,2,True) as stream:
        assert stream.read() == b"12"
