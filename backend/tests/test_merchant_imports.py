import io
from datetime import UTC, datetime, timedelta

import pytest_asyncio
from openpyxl import Workbook, load_workbook
from sqlalchemy import select

from app.models import ImportBatch, Plan, Product, User
from app.services import publication, spreadsheets, stock

ROOT = "/api/admin/imports/"
BASE = "/api/admin/catalog/products/"


@pytest_asyncio.fixture
async def operator(client, session, auth_headers):
    client.headers.update(auth_headers)
    assert (await client.get(ROOT + "products/history")).status_code == 403
    user = await session.scalar(select(User).where(User.email == "buyer@example.com"))
    user.is_admin = True
    await session.commit()
    return client


async def stage(client, kind, file, extension="csv", mapping=None):
    path = ROOT + kind + "/"
    response = await client.post(path + "upload", files={"file": ("data." + extension, file)})
    assert response.status_code == 200, response.text
    data = response.json()
    batch = path + "batch/" + data["id"]
    response = await client.post(
        batch + "/preview", json={"revision": 1, "mapping": mapping or data["mapping"]}
    )
    assert response.status_code == 200, response.text
    return batch, response.json()


async def apply(client, batch):
    result = await client.post(batch + "/commit", json={"revision": 2})
    assert result.status_code == 200, result.text
    assert (await client.post(batch + "/commit", json={"revision": 2})).status_code == 409


async def test_xlsx_products_variants_stock_and_updates(operator, session):
    for kind in ("products", "variants", "customers", "inventory"):
        template = await operator.get(ROOT + kind + "/template")
        assert template.status_code == 200, template.text
        path, preview = await stage(operator, kind, template.content, "xlsx")
        assert preview["status"] == "ready", preview
        assert (await operator.get(path)).json() == preview
        if kind == "products":
            assert not await session.scalar(select(Product))
        await apply(operator, path)
        assert not await session.scalar(select(ImportBatch.payload).where(ImportBatch.id == preview["id"]))
        if kind != "inventory":
            exported = await operator.get(ROOT + kind + "/export?format=csv")
            assert exported.content.startswith(b"\xef\xbb\xbf")
            assert (await stage(operator, kind, exported.content))[1]["status"] == "ready"
    plan = await session.scalar(select(Plan))
    assert plan.price_irr == 2500000 and plan.barcode == "001234567890"
    assert await stock.stock_count(session, plan.id) == 5
    user = await session.scalar(select(User).where(User.email == "sample@example.com"))
    assert not user.is_admin and not user.email_verified and user.tags == ["حضوری", "همکار"]
    path, preview = await stage(
        operator, "products", "Code,Text\nMUG-GR,ماگ جدید", mapping={"sku": "Code", "name": "Text"}
    )
    assert preview["results"][0]["action"] == "ویرایش"
    await apply(operator, path)
    assert (await session.scalar(select(Product.name))) == "ماگ جدید"


async def test_invalid_rows_and_stale_preview_are_atomic(operator, session, catalog):
    path, preview = await stage(operator, "products", "slug,name\nnew-one,اول\nnew-one,دوم\n?,سوم")
    assert preview["errors"] == 2
    assert (await operator.post(path + "/commit", json={"revision": 2})).status_code == 409
    assert not await session.scalar(select(Product.id).where(Product.slug == "new-one"))
    path, preview = await stage(operator, "products", "slug,name\nchatgpt-plus,نمونه\nother,سایر")
    original = await session.get(Product, catalog["product_id"])
    original.name = "concurrent"
    await session.commit()
    assert (await operator.post(path + "/commit", json={"revision": 2})).status_code == 409
    assert not await session.scalar(select(Product.id).where(Product.slug == "other"))
    assert await session.scalar(select(Product.name)) == "concurrent"


async def test_csv_excel_safety_and_permissions(operator, session):
    book = Workbook()
    book.active.append(["name"])
    book.active.append(["=3+3"])
    buf = io.BytesIO()
    book.save(buf)
    for name, file in (("x.xlsx", buf.getvalue()), ("x.csv", b"\x00"), ("x.xlsx", b"not an Excel file")):
        response = await operator.post(ROOT + "products/upload", files={"file": (name, file)})
        assert response.status_code == 422
    assert "'=1" in spreadsheets.file_bytes(["test"], [["=1"]], "csv").decode()
    cell = load_workbook(io.BytesIO(spreadsheets.file_bytes(["test"], [["=1"]], "xlsx"))).active["A2"]
    assert cell.data_type == "s"
    staff = await session.scalar(select(User))
    staff.staff_role = "support"
    await session.commit()
    assert (await operator.get(ROOT + "customers/export")).status_code == 403
    assert (await operator.get(ROOT + "products/history")).status_code == 403
    assert (await operator.get(ROOT + "customers/history")).status_code == 200


async def test_publication_copy_schedule_and_archive(operator, session, catalog):
    product = {"slug": "draft-without-plans", "name": "پیش‌نویس"}
    draft_only = await operator.post("/api/admin/products", json={**product, "is_active": False})
    update = "/api/admin/products/" + draft_only.json()["id"]
    assert (await operator.put(update, json={**product, "is_active": True})).status_code == 422
    path = BASE + catalog["product_id"]
    copy = await operator.post(path + "/duplicate", json={"slug": "copy"})
    assert copy.status_code == 200, copy.text
    uid = copy.json()["id"]
    draft = (await operator.get("/api/admin/products?state=draft&q=copy")).json()[0]
    assert draft["id"] == uid and draft["plans"][0]["stock"] == 0
    assert draft["plans"][0]["id"] != catalog["plan_id"]
    pub = BASE + uid + "/publication"
    due = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    assert (await operator.put(pub, json={"action": "schedule", "publish_at": due})).status_code == 200
    assert (await operator.get("/api/products/copy")).status_code == 404
    row = await session.get(Product, uid)
    row.publish_at = datetime.now(UTC) - timedelta(days=1)
    await session.commit()
    assert await publication.publish_due(session) == 1
    assert (await operator.get("/api/products/copy")).status_code == 200
    assert (await operator.put(pub, json={"action": "archive"})).status_code == 200
    assert (await operator.get("/api/products/copy")).status_code == 404
    assert (await operator.put(pub, json={"action": "publish"})).status_code == 409
    assert (await operator.put(pub, json={"action": "restore"})).status_code == 200
    assert (await operator.get("/api/products/copy")).status_code == 404
    assert (await operator.get("/api/products/" + catalog["slug"])).status_code == 200
