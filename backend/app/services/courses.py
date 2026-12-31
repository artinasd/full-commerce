"""Course stock and payment-backed access shared by commerce and learning."""

from datetime import UTC, datetime

from fastapi import HTTPException, Response
from sqlalchemy import false, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.core.config import get_settings
from app.models.courses import Course, CourseEnrollment
from app.models.models import Order, OrderLine, Payment, Plan, Product, User

VIDEO_TYPES = frozenset({"video/mp4", "video/webm"})
ASSESSMENT = "__assessment__"


def enabled() -> bool:
    return "courses" in get_settings().store.commerce.industries


def require_enabled():
    if not enabled():
        raise HTTPException(404, "دوره‌های آموزشی فعال نیستند")


def private(response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"


async def offers(session: AsyncSession, plan_ids: list[str]) -> dict[str, Course]:
    if not enabled() or not plan_ids:
        return {}
    statement = (
        select(Course)
        .options(load_only(Course.id, Course.plan_id, Course.access_days))
        .where(Course.plan_id.in_(plan_ids), Course.is_published)
    )
    return {course.plan_id: course for course in await session.scalars(statement)}


def published_plan():
    if not enabled():
        return false()
    return select(Course.id).where(Course.plan_id == Plan.id, Course.is_published).correlate(Plan).exists()


def public_courses():
    return (
        select(Course)
        .join(Plan, Plan.id == Course.plan_id)
        .join(Product, Product.id == Plan.product_id)
        .where(Course.is_published, Product.is_active, Plan.is_active, Plan.fulfillment == "download")
    )


async def get_course(session: AsyncSession, course_id: str) -> Course:
    course = await session.get(Course, course_id)
    if not course:
        raise HTTPException(404, "دوره پیدا نشد")
    return course


def purchases():
    payment_verified = select(Payment.id).where(
        Payment.order_id == Order.id,
        Payment.user_id == Order.user_id,
        Payment.kind == "order",
        Payment.status == "paid",
        Payment.verified_at.is_not(None),
    ).correlate(Order).exists()
    return (
        select(OrderLine.course_id, OrderLine.expires_at, Order.user_id)
        .join(Order, Order.id == OrderLine.order_id)
        .where(
            OrderLine.course_id.is_not(None),
            OrderLine.fulfillment == "download",
            OrderLine.status == "delivered",
            OrderLine.refunded_at.is_(None),
            Order.paid_at.is_not(None),
            Order.is_cart,
            payment_verified,
        )
    )


def expiry(dates: list[datetime | None]) -> datetime | None:
    if None in dates:
        return None
    return max(as_utc(value) for value in dates if value is not None)


def as_utc(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


async def access(session: AsyncSession, user: User, course: Course, *, allow_expired: bool = False):
    dates = [
        row.expires_at
        for row in await session.execute(
            purchases().where(Order.user_id == user.id, OrderLine.course_id == course.id)
        )
    ]
    if not dates:
        raise HTTPException(404, "دسترسی به دوره موجود نیست")
    deadline = expiry(dates)
    override = await session.get(CourseEnrollment, (course.id, user.id))
    if override and override.blocked:
        raise HTTPException(403, "دسترسی به این دوره متوقف شده است")
    if not allow_expired and deadline and deadline <= datetime.now(UTC):
        raise HTTPException(410, "مهلت دسترسی به این دوره پایان یافته است")
    return deadline


def lessons(course: Course) -> dict[str, dict]:
    return {lesson["id"]: lesson for chapter in course.chapters for lesson in chapter["lessons"]}


def lesson_by_id(course: Course, lesson_id: str) -> dict:
    lesson = lessons(course).get(lesson_id)
    if lesson is None:
        raise HTTPException(404, "درس پیدا نشد")
    return lesson


def quiz_view(quiz: dict | None) -> dict | None:
    if not quiz:
        return None
    return {
        "passing_percent": quiz["passing_percent"],
        "questions": [{"prompt": q["prompt"], "options": q["options"]} for q in quiz["questions"]],
    }


def summary(course: Course) -> dict:
    return {
        "id": course.id, "plan_id": course.plan_id, "title": course.title,
        "instructor": course.instructor, "instructor_bio": course.instructor_bio,
        "access_days": course.access_days,
    }


async def seed_fixture(session: AsyncSession, product: Product, config: dict | bool):
    """Create one idempotent course for a disposable preset catalog."""
    from app.schemas.courses import CourseIn

    plan_id = await session.scalar(
        select(Plan.id).where(Plan.product_id == product.id, Plan.fulfillment == "download", Plan.asset_id.is_(None))
        .order_by(Plan.sort_order, Plan.id).limit(1)
    )
    if not enabled() or not plan_id:
        raise ValueError(f"Course fixture {product.slug} needs the courses module and a download variant")
    if await session.scalar(select(Course.id).where(Course.plan_id == plan_id)):
        return
    quiz = {
        "questions": [{
            "prompt": "برای یافتن نمونه‌های خوب چه روشی مناسب‌تر است؟",
            "options": ["مقایسهٔ چند نمونه با معیارهای روشن", "انتخاب نخستین نمونه بدون بررسی"],
            "correct": 0,
        }],
    }
    data = {
        "expected_revision": 0,
        "title": product.name,
        "instructor": "سارا رضایی",
        "instructor_bio": "مدرس طراحی، با تجربهٔ اجرای کارگاه‌های عملی برای تیم‌های کوچک.",
        "is_published": True,
        "assessment": quiz,
        "chapters": [
            {"title": "مشاهده و یادداشت", "lessons": [{
                "id": "intro", "title": "از مشاهده تا ایده", "preview": True,
                "body": "سه نمونه از محیط اطراف خود انتخاب کنید و دربارهٔ شکل، کاربرد و مخاطب هر کدام یادداشت بنویسید.",
            }]},
            {"title": "تمرین و بازبینی", "lessons": [{
                "id": "practice", "title": "مقایسهٔ نمونه‌ها", "quiz": quiz,
                "body": "یادداشت‌ها را با دو معیار خوانایی و تناسب با کاربرد مرور کنید. برای هر انتخاب یک دلیل بنویسید.",
            }]},
        ],
        **(config if isinstance(config, dict) else {}),
    }
    payload = CourseIn.model_validate(data)
    session.add(Course(plan_id=plan_id, revision=1, **payload.model_dump(exclude={"expected_revision"})))
