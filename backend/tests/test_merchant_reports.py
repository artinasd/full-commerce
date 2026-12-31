import base64
import csv
import io
from datetime import UTC, datetime, timedelta

from openpyxl import load_workbook
from PIL import Image

from app.models import Order, Plan
from tests.test_shipping import goods, intent  # noqa: F401

API = "/api/admin/merchant"
WINDOW = "?start=2026-03-20&end=2026-03-22"


async def test_exact_report_and_balanced_exports(client, goods, session, auth_headers):  # noqa: F811
    staff, item = goods
    plan = await session.get(Plan, item["plan_id"])
    plan.cost_irr = 0
    await session.commit()
    body = await intent(client, [item], "wallet")
    purchase = await client.post(
        "/api/cart/checkout", headers={**auth_headers, "Idempotency-Key": "merchant-report"}, json=body
    )
    order = purchase.json()["order"]
    url = f"/api/admin/orders/{order['id']}/lines/{order['lines'][0]['id']}/refund"
    assert (await client.post(url, headers=staff, json={"reason": "Report test"})).is_success
    invoice = await client.get(f"/api/orders/{order['id']}/invoice", headers=staff)
    assert invoice.is_success
    assert "بازپرداخت بخشی از سفارش" in invoice.text and "مبلغ ردیف" in invoice.text
    assert "ریال" in invoice.text and "partially_refunded" not in invoice.text
    record = await session.get(Order, order["id"])
    record.paid_at = datetime(2026, 3, 20, 20, 31, tzinfo=UTC)
    record.lines[0].refunded_at = record.paid_at + timedelta(days=1)
    plan.cost_irr = 80000
    plan.price_irr = 999999
    await session.commit()

    report = API + "/report" + WINDOW
    assert (await client.get(report, headers=auth_headers)).status_code == 403
    result = await client.get(report, headers=staff)
    assert result.is_success, result.text
    data = result.json()
    summary = data["summary"]
    assert summary["gross"] == "400020" and summary["net"] == summary["refund"] == "200010"
    assert summary["tax"] == "10001" and summary["shipping"] == "50" and summary["collected"] == "210061"
    assert summary["cost"] == "0" and summary["profit"] == "200010"
    assert summary["orders"] == summary["new_customers"] == "1"
    assert [r["net"] for r in data["daily"]] == ["0", "400020", "-200010"]
    for group in ("products", "categories", "brands"):
        assert data[group][0]["net"] == "200010"

    for fmt in ("csv", "xlsx"):
        response = await client.get(API + "/journal" + WINDOW + "&adapter=" + fmt, headers=staff)
        assert response.is_success, response.text
        rows = (
            list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
            if fmt == "csv"
            else list(load_workbook(io.BytesIO(response.content)).active.values)
        )
        assert len(rows) == 13
        assert sum(int(r[-2]) - int(r[-1]) for r in rows[1:]) == 0
        assert {str(r[4]) for r in rows[1:]} == {"1101", "4101", "4202", "4102", "2101"}
    workbook = await client.get(API + "/report.xlsx" + WINDOW, headers=staff)
    assert "روزانه" in load_workbook(io.BytesIO(workbook.content)).sheetnames
    # A returned unit written off instead of restocked retains its full cost.
    record.lines[0].restocked = False
    record.lines[0].cost_irr = 75000
    await session.commit()
    result = (await client.get(report, headers=staff)).json()
    assert result["summary"]["cost"] == "75000" and result["summary"]["profit"] == "125010"
    record.lines[1].cost_irr = None
    await session.commit()
    result = (await client.get(report, headers=staff)).json()
    assert result["summary"]["cost"] is result["summary"]["profit"] is None
    assert result["summary"]["unknown_cost"] == "1"


async def test_merchant_config_and_checkout(client, goods, auth_headers):  # noqa: F811
    staff, item = goods
    path = API + "/settings"
    assert (await client.get(path, headers=auth_headers)).status_code == 403
    initial = (await client.get(path, headers=staff)).json()
    assert "zarinpal_merchant_id" not in initial and "smtp_password" not in initial
    prefs = initial["values"]
    stale = await intent(client, [item])
    rules = initial["baseline"]
    rules["zones"][0]["irr"] = 201
    logo = io.BytesIO()
    Image.new("RGB", (12, 12)).save(logo, "PNG")
    payload = {
        **prefs,
        "accounting": False,
        "shipping": rules,
        "tax_id": "non-public",
        "name": "تجارت نمونه",
        "upload": base64.b64encode(logo.getvalue()).decode(),
    }
    saved = await client.put(path, headers=staff, json=payload)
    assert saved.is_success, saved.text
    assert (await client.put(path, headers=staff, json=payload)).status_code == 409
    identity = (await client.get("/api/store/identity")).json()
    assert identity["name"] == payload["name"] and "tax_id" not in identity
    assert (await client.get(identity["logo"])).headers["content-type"] == "image/webp"
    assert (await client.get(API + "/journal" + WINDOW + "&adapter=csv", headers=staff)).status_code == 404
    assert (await intent(client, [item]))["expected_amount"] == stale["expected_amount"] + 100
    response = await client.post(
        "/api/cart/checkout", headers={**auth_headers, "Idempotency-Key": "stale-shipping"}, json=stale
    )
    assert response.status_code == 409
    assert (
        await client.put(path, headers=staff, json={**prefs, "social": ["javascript:alert()"]})
    ).status_code == 422


async def test_merchandising_conflicts_and_staff_self_service(client, goods, catalog, auth_headers):  # noqa: F811
    staff, item = goods
    first = {"id": catalog["plan_id"], "price_irr": 790000, "expected_irr": 690000}
    second = {"id": item["plan_id"], "price_irr": 250000, "expected_irr": 100000}
    url = "/api/admin/catalog/prices"
    assert (await client.put(url, headers=auth_headers, json={"rows": [first]})).status_code == 403
    assert (await client.put(url, headers=staff, json={"rows": [first, second]})).status_code == 409
    second["expected_irr"] = 200010
    assert (await client.put(url, headers=staff, json={"rows": [first, second]})).json() == {"updated": 2}
    assert (await client.put(url, headers=staff, json={"rows": [first]})).status_code == 409
    account = API + "/account"
    change = {"name": "مدیر نمونه", "current": "incorrect", "password": "new-example-password"}
    assert (await client.patch(account, headers=staff, json=change)).status_code == 422
    change["current"] = "ShopAdmin123"
    assert (await client.patch(account, headers=staff, json=change)).is_success
    assert (await client.get(API, headers=staff)).status_code == 401
    result = await client.post(
        "/api/auth/login", json={"email": "staff@example.com", "password": change["password"]}
    )
    assert result.json()["user"]["first_name"] == change["name"]
