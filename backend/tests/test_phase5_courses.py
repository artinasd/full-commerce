"""Verify course authoring, real shared checkout transitions and entitlement boundaries."""

import json
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_access_token
from app.core.store import load_store
from app.models.courses import Course
from app.models.models import OrderLine, Payment, Plan, Product, User, utcnow
from app.services import payments


@pytest.fixture
async def academy(session, monkeypatch, tmp_path):
    profile = load_store("retail")
    profile = profile.model_copy(update={
        "commerce": profile.commerce.model_copy(update={"industries": frozenset({"courses"})}),
    })
    state = {"store": profile}
    monkeypatch.setattr("app.core.config.load_store", lambda _: state["store"])
    settings = get_settings()
    monkeypatch.setattr(settings, "digital_local_root", str(tmp_path / "objects"))
    monkeypatch.setattr(settings, "digital_stage_root", str(tmp_path / "staging"))
    monkeypatch.setattr(settings, "zarinpal_merchant_id", "12345678-1234-4234-8234-123456789abc")
    monkeypatch.setattr(settings, "zarinpal_sandbox", True)

    product = Product(slug="graphic-design", name="طراحی گرافیک")
    staff = User(
        email="instructor@example.com", first_name="مدرس", referral_code="COURSE-STAFF", is_admin=True,
    )
    outsider = User(email="guest-student@example.com", first_name="مهمان", referral_code="COURSE-GUEST")
    session.add_all([product, staff, outsider])
    await session.flush()
    plan = Plan(product_id=product.id, name="دورهٔ مقدماتی", fulfillment="download", price_irr=840_000)
    session.add(plan)
    await session.commit()
    yield product, plan, {"Authorization": f"Bearer {create_access_token(staff.id)}"}, {
        "Authorization": f"Bearer {create_access_token(outsider.id)}"
    }, state
    payments.set_transport_override(None)


async def upload(client, staff, filename, content_type, content):
    response = await client.post("/api/admin/digital/uploads", headers=staff, json={
        "filename": filename, "content_type": content_type, "size_bytes": len(content),
    })
    assert response.status_code == 201, response.text
    path = "/api/admin/digital/uploads/" + response.json()["id"]
    response = await client.patch(
        path + "?offset=0", headers={**staff, "Content-Type": "application/octet-stream"}, content=content,
    )
    assert response.status_code == 200, response.text
    response = await client.post(path + "/finish", headers=staff)
    assert response.status_code == 200, response.text
    return response.json()["id"]


async def buy(client, session, auth_headers, plan_id):
    gateway_amounts = []

    def gateway(request: httpx.Request):
        body = json.loads(request.content)
        gateway_amounts.append(body["amount"])
        if request.url.path.endswith("/request.json"):
            return httpx.Response(200, json={"data": {"code": 100, "authority": "A000000000000000000000000011"}})
        if request.url.path.endswith("/verify.json"):
            return httpx.Response(200, json={"data": {"code": 100, "ref_id": 121212, "fee": 0}})
        return httpx.Response(404)

    payments.set_transport_override(httpx.MockTransport(gateway))
    payload = {"items": [{"plan_id": plan_id, "quantity": 1}]}
    response = await client.post("/api/cart/quote", json=payload, headers=auth_headers)
    assert response.status_code == 200, response.text
    quote = response.json()
    response = await client.post("/api/cart/checkout", headers={**auth_headers, "Idempotency-Key": "course-purchase"}, json={
        **payload, "payment_method": "rial", "expected_amount": quote["amounts"]["rial"], "quote_id": quote["quote_id"],
    })
    assert response.status_code == 201, response.text
    order = response.json()["order"]
    payment = await session.get(Payment, response.json()["payment"]["id"])
    assert gateway_amounts == [quote["amounts"]["rial"]]
    return order, payment, gateway_amounts


async def confirm(client, session, payment, amounts):
    response = await client.get(
        "/api/payments/zarinpal/callback", params={"Authority": payment.authority, "Status": "OK"},
        follow_redirects=False,
    )
    assert response.status_code == 302, response.text
    assert "paid=1" in response.headers["location"]
    await session.refresh(payment)
    assert payment.verified_at
    assert amounts == [payment.amount, payment.amount]


async def test_course_purchase_classroom_certificate_and_refund(client, session, academy, auth_headers):
    product, plan, staff, outsider, state = academy
    video_bytes = b"example video bytes for transport only"
    video = await upload(client, staff, "lesson.mp4", "video/mp4", video_bytes)
    sample = await upload(client, staff, "preview.webm", "video/webm", b"Free sample")
    resource = await upload(client, staff, "worksheet.txt", "text/plain", b"Worksheet")
    quiz = {"questions": [{"prompt": "کدام گزینه درست است؟", "options": ["الف", "ب"], "correct": 1}]}
    draft = {
        "expected_revision": 0, "title": product.name, "instructor": "سارا رضایی",
        "access_days": 0, "assessment": quiz,
        "chapters": [{"title": "فصل اول", "lessons": [
            {"id": "intro", "title": "مقدمه", "preview": True, "body": "معرفی عمومی",
             "video_id": sample, "duration_seconds": 10, "resources": [resource]},
            {"id": "private", "title": "درس خصوصی", "body": "محتوای اختصاصی", "video_id": video,
             "duration_seconds": 50, "resources": [resource], "quiz": quiz},
        ]}],
    }
    editor = "/api/admin/courses/offers/" + plan.id
    response = await client.put(editor, json=draft, headers=outsider)
    assert response.status_code == 403
    response = await client.put(editor, json=draft, headers=staff)
    assert response.status_code == 200, response.text
    course_id = response.json()["id"]
    product_courses = "/api/courses/products/" + product.id
    assert (await client.get(product_courses)).json() == []
    quote = {"items": [{"plan_id": plan.id, "quantity": 1}]}
    assert (await client.post("/api/cart/quote", json=quote)).status_code == 409
    response = await client.put(editor, json={**draft, "is_published": True}, headers=staff)
    assert response.status_code == 409
    response = await client.put(editor, json={**draft, "expected_revision": 1, "is_published": True}, headers=staff)
    assert response.status_code == 200, response.text
    public = (await client.get(product_courses)).json()[0]
    assert public["chapters"][0]["lessons"][0]["body"] == "معرفی عمومی"
    assert "محتوای اختصاصی" not in str(public) and video not in str(public) and resource not in str(public)
    sample_url = "/api/courses/" + course_id + "/lessons/intro/media/"
    response = await client.get(sample_url + sample, headers={"Range": "bytes=0-3"})
    assert response.status_code == 206 and response.content == b"Free"
    assert (await client.get(sample_url + resource)).status_code == 401
    response = await client.get("/api/catalog/search?available=true")
    assert response.status_code == 200, response.text
    assert any(p["id"] == product.id for p in response.json()["items"])

    order, payment, amounts = await buy(client, session, auth_headers, plan.id)
    assert order["lines"][0]["course_id"] == course_id and order["lines"][0]["status"] == "pending_payment"
    library = "/api/account/courses"
    classroom = library + "/" + course_id
    media = "/api/courses/" + course_id + "/lessons/private/media/"
    assert (await client.get(library, headers=auth_headers)).json() == []
    assert (await client.get(media + video, headers=auth_headers)).status_code == 404
    await confirm(client, session, payment, amounts)
    assert (await client.get(library, headers=auth_headers)).json()[0]["expires_at"] is None
    assert (await client.get(classroom, headers=outsider)).status_code == 404
    assert (await client.get(media + video)).status_code == 401
    response = await client.get(media + video, headers={**auth_headers, "Range": "bytes=2-6"})
    assert response.status_code == 206 and response.content == video_bytes[2:7]
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["cache-control"] == "private, no-store"
    response = await client.get(media + resource, headers=auth_headers)
    assert response.status_code == 200 and response.content == b"Worksheet"
    assert response.headers["content-disposition"].startswith("attachment")

    response = await client.get(classroom, headers=auth_headers)
    assert response.status_code == 200, response.text
    lesson = response.json()["chapters"][0]["lessons"][1]
    assert lesson["body"] == "محتوای اختصاصی" and lesson["resources"][0]["id"] == resource
    assert "correct" not in response.text
    progress = {"expected_revision": 2, "completed": True, "playback_seconds": 31}
    progress_route = classroom + "/lessons/private/progress"
    assert (await client.put(progress_route, json=progress, headers=auth_headers)).status_code == 409
    response = await client.put(progress_route, json={**progress, "completed": False}, headers=auth_headers)
    assert response.json() == {"playback_seconds": 31, "completed": False}
    assert (await client.get(classroom, headers=auth_headers)).json()["chapters"][0]["lessons"][1]["playback_seconds"] == 31
    attempt = {"expected_revision": 2, "answers": [1]}
    response = await client.post(classroom + "/quizzes/private", json={**attempt, "answers": [0]}, headers=auth_headers)
    assert response.json() == {"correct": 0, "total": 1, "passed": False}
    assert (await client.post(classroom + "/quizzes/private", json=attempt, headers=auth_headers)).json()["passed"]
    assert (await client.put(progress_route, json=progress, headers=auth_headers)).json()["completed"]
    response = await client.put(classroom + "/lessons/intro/progress", json={
        "expected_revision": 2, "completed": True,
    }, headers=auth_headers)
    assert response.status_code == 200
    certificate = classroom + "/certificate"
    assert (await client.post(certificate, headers=auth_headers)).status_code == 409
    assert (await client.post(classroom + "/quizzes/__assessment__", json=attempt, headers=auth_headers)).json()["passed"]
    first = await client.post(certificate, headers=auth_headers)
    assert first.status_code == 200, first.text
    assert (await client.post(certificate, headers=auth_headers)).json()["number"] == first.json()["number"]

    response = await client.post(classroom + "/questions", json={"body": "برای تمرین چه نمونه‌ای مناسب است؟"}, headers=auth_headers)
    assert response.status_code == 201
    question_id = response.json()["id"]
    response = await client.put(classroom + "/review", json={"body": "تمرین‌ها بسیار روشن بودند.", "rating": 5}, headers=auth_headers)
    assert response.status_code == 200
    admin = "/api/admin/courses/" + course_id
    response = await client.get(admin + "/enrollments", headers=staff)
    student_id = response.json()[0]["user_id"]
    enrollment = admin + "/enrollments/" + student_id
    assert (await client.put(enrollment, json={"blocked": True}, headers=staff)).status_code == 200
    assert (await client.get(classroom, headers=auth_headers)).status_code == 403
    assert (await client.put(enrollment, json={"blocked": False}, headers=staff)).status_code == 200
    assert (await client.put(admin + "/questions/" + question_id, json={
        "answer": "سه نمونهٔ روشن و مرتبط انتخاب کنید.", "status": "published",
    }, headers=staff)).status_code == 200
    assert (await client.put(admin + "/reviews/" + student_id, json={"status": "published"}, headers=staff)).status_code == 200
    assert (await client.get(product_courses)).json()[0]["reviews"][0]["rating"] == 5

    profile = state["store"]
    state["store"] = profile.model_copy(update={"commerce": profile.commerce.model_copy(update={"industries": frozenset()})})
    assert (await client.get(product_courses)).status_code == 404
    assert (await client.get(sample_url + sample)).status_code == 401
    assert (await client.get("/api/admin/courses", headers=staff)).status_code == 404
    assert (await client.post("/api/cart/quote", json=quote)).status_code == 409
    assert (await client.get(classroom, headers=auth_headers)).status_code == 200
    state["store"] = profile

    response = await client.post(
        f"/api/admin/orders/{order['id']}/lines/{order['lines'][0]['id']}/refund", headers=staff,
        json={"reason": "درخواست مشتری", "method": "manual_bank", "reference": "COURSE-REF-001"},
    )
    assert response.status_code == 200, response.text
    assert (await client.get(classroom, headers=auth_headers)).status_code == 404
    assert (await client.get(certificate, headers=auth_headers)).status_code == 404
    assert (await client.get(media + video, headers=auth_headers)).status_code == 404
    assert (await client.get(library, headers=auth_headers)).json() == []


async def test_timed_course_preserves_the_reserved_term(client, session, academy, auth_headers):
    product, plan, _, _, _ = academy
    course = Course(
        plan_id=plan.id, title=product.name, instructor="مدرس", instructor_bio="",
        chapters=[{"title": "فصل اول", "lessons": [{"id": "timed", "title": "درس"}]}],
        is_published=True, access_days=5,
    )
    session.add(course)
    await session.commit()
    order, payment, amounts = await buy(client, session, auth_headers, plan.id)
    assert order["lines"][0]["duration_days"] == 5
    course.access_days = 0
    await session.commit()
    await confirm(client, session, payment, amounts)
    line = await session.scalar(select(OrderLine).where(OrderLine.id == order["lines"][0]["id"]))
    assert line.expires_at - line.delivered_at == timedelta(days=5)
    line.expires_at = utcnow() - timedelta(seconds=1)
    await session.commit()
    response = await client.get("/api/account/courses/" + course.id, headers=auth_headers)
    assert response.status_code == 410, response.text
