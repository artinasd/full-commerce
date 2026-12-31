"""Published course catalog, protected classroom and merchant authoring."""

from collections import defaultdict
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin import _notify_restock
from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import get_current_user, get_optional_user, require_permissions
from app.models.courses import (
    Course,
    CourseAttempt,
    CourseCertificate,
    CourseEnrollment,
    CourseProgress,
    CourseQuestion,
    CourseReview,
)
from app.models.models import Order, OrderLine, Plan, Product, User, utcnow
from app.schemas.courses import (
    AttemptIn,
    CourseIn,
    EnrollmentIn,
    ModerationIn,
    ProgressIn,
    QuestionIn,
    ReviewIn,
)
from app.services import audit, courses

router = APIRouter(tags=["courses"])
account = APIRouter(prefix="/account/courses", dependencies=[Depends(courses.private)])
admin = APIRouter(prefix="/admin/courses", dependencies=[Depends(courses.require_enabled), Depends(courses.private)])
DB = Annotated[AsyncSession, Depends(get_session)]
Buyer = Annotated[User, Depends(get_current_user)]
Staff = Annotated[User, Depends(require_permissions("catalog"))]
EnrollmentStaff = Annotated[User, Depends(require_permissions("catalog", "orders"))]
Offset = Annotated[int, Query(ge=0, le=50000)]


async def media_files(session: AsyncSession, file_ids: set[str]):
    from app.models.digital import StoredFile

    return {
        row.id: row
        for row in await session.scalars(select(StoredFile).where(StoredFile.id.in_(file_ids)))
    } if file_ids else {}


def public_lesson(lesson: dict) -> dict:
    basic = {key: lesson[key] for key in ("id", "title", "preview", "duration_seconds")}
    if lesson["preview"]:
        basic.update({key: lesson[key] for key in ("body", "video_id", "caption_id")})
    return basic


@router.get("/courses/products/{product_id}", dependencies=[Depends(courses.require_enabled)])
async def product_courses(product_id: str, session: DB):
    if "download" not in get_settings().store.commerce.fulfillments:
        raise HTTPException(404, "فروش دوره فعال نیست")
    rows = await session.scalars(
        courses.public_courses().where(Plan.product_id == product_id).order_by(Plan.sort_order, Course.id).limit(30)
    )
    return [
        {
            **courses.summary(course),
            "chapters": [
                {"title": chapter["title"], "lessons": [public_lesson(lesson) for lesson in chapter["lessons"]]}
                for chapter in course.chapters
            ],
            "reviews": [
                {"rating": r.rating, "body": r.body}
                for r in await session.scalars(
                    select(CourseReview)
                    .where(CourseReview.course_id == course.id, CourseReview.status == "published")
                    .order_by(CourseReview.created_at.desc(), CourseReview.user_id).limit(10)
                )
            ],
        }
        for course in rows
    ]


@router.get("/courses/{course_id}/lessons/{lesson_id}/media/{file_id}")
async def media(
    course_id: str, lesson_id: str, file_id: str, request: Request, session: DB,
    user: Annotated[User | None, Depends(get_optional_user)],
):
    from app.services.digital_storage import file_response

    course = await courses.get_course(session, course_id)
    lesson = courses.lesson_by_id(course, lesson_id)
    inline = file_id == lesson["video_id"] or file_id == lesson["caption_id"]
    if not inline and file_id not in lesson["resources"]:
        raise HTTPException(404, "فایل پیدا نشد")
    public = (
        inline and lesson["preview"] and courses.enabled() and "download" in get_settings().store.commerce.fulfillments
        and await session.scalar(courses.public_courses().with_only_columns(Course.id).where(Course.id == course_id))
    )
    if not public:
        if not user:
            raise HTTPException(401, "ورود به حساب لازم است")
        await courses.access(session, user, course)
    files = await media_files(session, {file_id})
    stored = files.get(file_id)
    if not stored:
        raise HTTPException(404, "فایل پیدا نشد")
    if inline and stored.content_type not in courses.VIDEO_TYPES | {"text/vtt"}:
        raise HTTPException(404, "پخش این فایل ممکن نیست")
    # Release the authorization transaction before a potentially long media stream.
    await session.close()
    return await file_response(stored, request, inline=inline)


@account.get("")
async def library(user: Buyer, session: DB):
    records: dict[str, list] = defaultdict(list)
    statement = courses.purchases().where(Order.user_id == user.id).order_by(OrderLine.course_id)
    for course_id, expires_at, _ in await session.execute(statement):
        records[course_id].append(expires_at)
    if not records:
        courses.require_enabled()
        return []
    now = utcnow()
    blocked = set(await session.scalars(
        select(CourseEnrollment.course_id).where(CourseEnrollment.user_id == user.id, CourseEnrollment.blocked)
    ))
    return [
        {**courses.summary(course), "expires_at": deadline, "expired": bool(deadline and deadline <= now)}
        for course in await session.scalars(select(Course).where(Course.id.in_(records)).order_by(Course.title, Course.id))
        if course.id not in blocked
        for deadline in [courses.expiry(records[course.id])]
    ]


@account.get("/{course_id}")
async def classroom(course_id: str, user: Buyer, session: DB):
    course = await courses.get_course(session, course_id)
    deadline = await courses.access(session, user, course)
    progress = {
        row.lesson_id: row for row in await session.scalars(
            select(CourseProgress).where(CourseProgress.course_id == course_id, CourseProgress.user_id == user.id)
        )
    }
    files = await media_files(session, {key for lesson in courses.lessons(course).values() for key in lesson["resources"]})
    questions = await session.scalars(
        select(CourseQuestion).where(
            CourseQuestion.course_id == course_id,
            or_(CourseQuestion.user_id == user.id, CourseQuestion.status == "published"),
        ).order_by(CourseQuestion.created_at.desc(), CourseQuestion.id).limit(30)
    )
    return {
        **courses.summary(course),
        "revision": course.revision,
        "expires_at": deadline,
        "assessment": courses.quiz_view(course.assessment),
        "chapters": [
            {"title": chapter["title"], "lessons": [
                {
                    **{key: value for key, value in lesson.items() if key not in {"quiz", "resources"}},
                    "quiz": courses.quiz_view(lesson["quiz"]),
                    "resources": [
                        {"id": key, "filename": files[key].filename} for key in lesson["resources"] if key in files
                    ],
                    "playback_seconds": progress[lesson["id"]].playback_seconds if lesson["id"] in progress else 0,
                    "completed": bool(lesson["id"] in progress and progress[lesson["id"]].completed_at),
                }
                for lesson in chapter["lessons"]
            ]}
            for chapter in course.chapters
        ],
        "questions": [{"id": q.id, "body": q.body, "answer": q.answer, "status": q.status} for q in questions],
    }


async def serial_student(session: AsyncSession, user: User):
    # Serialize attempts, completion and staff overrides on the same account.
    # The no-op write also obtains the writer lock on SQLite.
    await session.execute(
        update(User).where(User.id == user.id).values(session_version=User.session_version)
    )


def expect_revision(course: Course, expected: int):
    if course.revision != expected:
        raise HTTPException(409, "نسخهٔ دوره تغییر کرده است. صفحه را تازه‌سازی کنید")


def student_attempt(course_id: str, user_id: str, lesson_id: str):
    return (
        CourseAttempt.course_id == course_id,
        CourseAttempt.user_id == user_id,
        CourseAttempt.lesson_id == lesson_id,
    )


async def has_passed(session: AsyncSession, course_id: str, user_id: str, lesson_id: str) -> bool:
    return bool(await session.scalar(select(CourseAttempt.id).where(
        *student_attempt(course_id, user_id, lesson_id), CourseAttempt.passed,
    ).limit(1)))


@account.put("/{course_id}/lessons/{lesson_id}/progress")
async def save_progress(course_id: str, lesson_id: str, payload: ProgressIn, user: Buyer, session: DB):
    await serial_student(session, user)
    course = await courses.get_course(session, course_id)
    await courses.access(session, user, course)
    expect_revision(course, payload.expected_revision)
    lesson = courses.lesson_by_id(course, lesson_id)
    if payload.playback_seconds is not None and payload.playback_seconds > lesson["duration_seconds"]:
        raise HTTPException(422, "موقعیت پخش خارج از زمان درس است")
    if payload.completed and lesson["quiz"] and not await has_passed(session, course_id, user.id, lesson_id):
        raise HTTPException(409, "برای تکمیل درس ابتدا آزمون آن را بگذرانید")
    row = await session.get(CourseProgress, (course_id, user.id, lesson_id))
    if not row:
        row = CourseProgress(course_id=course_id, user_id=user.id, lesson_id=lesson_id, playback_seconds=0)
        session.add(row)
    if payload.playback_seconds is not None:
        row.playback_seconds = payload.playback_seconds
    if payload.completed and not row.completed_at:
        row.completed_at = utcnow()
    row.updated_at = utcnow()
    await session.commit()
    return {"playback_seconds": row.playback_seconds, "completed": bool(row.completed_at)}


@account.post("/{course_id}/quizzes/{lesson_id}")
async def submit_quiz(course_id: str, lesson_id: str, payload: AttemptIn, user: Buyer, session: DB):
    await serial_student(session, user)
    course = await courses.get_course(session, course_id)
    await courses.access(session, user, course)
    expect_revision(course, payload.expected_revision)
    quiz = course.assessment if lesson_id == courses.ASSESSMENT else courses.lesson_by_id(course, lesson_id)["quiz"]
    if not quiz:
        raise HTTPException(404, "آزمون پیدا نشد")
    questions = quiz["questions"]
    if len(questions) != len(payload.answers) or any(
        answer >= len(question["options"]) for answer, question in zip(payload.answers, questions, strict=True)
    ):
        raise HTTPException(422, "برای همهٔ پرسش‌ها گزینهٔ معتبر انتخاب کنید")
    count = await session.scalar(select(func.count(CourseAttempt.id)).where(
        *student_attempt(course_id, user.id, lesson_id),
        CourseAttempt.created_at >= utcnow() - timedelta(days=1),
    ))
    if count >= 20:
        raise HTTPException(429, "سقف تلاش روزانهٔ این آزمون تکمیل شده است")
    correct = sum(answer == q["correct"] for answer, q in zip(payload.answers, questions, strict=True))
    passed = correct * 100 >= quiz["passing_percent"] * len(questions)
    row = CourseAttempt(
        course_id=course_id, user_id=user.id, lesson_id=lesson_id, revision=course.revision,
        correct=correct, total=len(questions), passed=passed,
    )
    session.add(row)
    await session.commit()
    return {"correct": row.correct, "total": row.total, "passed": row.passed}


def certificate_view(row: CourseCertificate) -> dict:
    return {
        "number": row.number, "course_title": row.course_title, "student_name": row.student_name,
        "instructor": row.instructor, "issued_at": courses.as_utc(row.issued_at),
    }


@account.get("/{course_id}/certificate")
async def get_certificate(course_id: str, user: Buyer, session: DB):
    course = await courses.get_course(session, course_id)
    await courses.access(session, user, course, allow_expired=True)
    row = await session.get(CourseCertificate, (course_id, user.id))
    if not row:
        raise HTTPException(404, "گواهینامه هنوز صادر نشده است")
    return certificate_view(row)


@account.post("/{course_id}/certificate")
async def issue_certificate(course_id: str, user: Buyer, session: DB):
    await serial_student(session, user)
    course = await courses.get_course(session, course_id)
    await courses.access(session, user, course)
    row = await session.get(CourseCertificate, (course_id, user.id))
    if row:
        return certificate_view(row)
    required = set(courses.lessons(course))
    completed = set(await session.scalars(select(CourseProgress.lesson_id).where(
        CourseProgress.course_id == course_id, CourseProgress.user_id == user.id,
        CourseProgress.completed_at.is_not(None),
    )))
    if not required or not required <= completed:
        raise HTTPException(409, "همهٔ درس‌های دوره را تکمیل کنید")
    if course.assessment and not await has_passed(session, course_id, user.id, courses.ASSESSMENT):
        raise HTTPException(409, "ابتدا ارزیابی پایانی دوره را بگذرانید")
    row = CourseCertificate(
        course_id=course_id, user_id=user.id, course_title=course.title,
        instructor=course.instructor, student_name=user.first_name or "دانشجو",
    )
    session.add(row)
    await session.commit()
    return certificate_view(row)


@account.post("/{course_id}/questions", status_code=201)
async def question(course_id: str, payload: QuestionIn, user: Buyer, session: DB):
    await serial_student(session, user)
    course = await courses.get_course(session, course_id)
    await courses.access(session, user, course)
    count = await session.scalar(select(func.count(CourseQuestion.id)).where(
        CourseQuestion.course_id == course_id, CourseQuestion.user_id == user.id,
        CourseQuestion.created_at > utcnow() - timedelta(days=1),
    ))
    if count >= 5:
        raise HTTPException(429, "سقف پرسش‌های روزانهٔ دوره تکمیل شده است")
    row = CourseQuestion(course_id=course_id, user_id=user.id, body=payload.body, answer="", status="pending")
    session.add(row)
    await session.commit()
    return {"id": row.id, "body": row.body, "answer": row.answer, "status": row.status}


@account.put("/{course_id}/review")
async def review(course_id: str, payload: ReviewIn, user: Buyer, session: DB):
    await serial_student(session, user)
    course = await courses.get_course(session, course_id)
    await courses.access(session, user, course)
    row = await session.get(CourseReview, (course_id, user.id))
    if not row:
        row = CourseReview(course_id=course_id, user_id=user.id)
        session.add(row)
    row.body, row.rating, row.status, row.created_at = payload.body, payload.rating, "pending", utcnow()
    await session.commit()
    return {"status": row.status}


@admin.get("")
async def available_offers(session: DB, staff: Staff, offset: Offset = 0, q: Annotated[str, Query(max_length=120)] = ""):
    statement = (
        select(Plan.id, Plan.name, Product.name, Course.id, Course.is_published)
        .join(Product, Product.id == Plan.product_id)
        .outerjoin(Course, Course.plan_id == Plan.id)
        .where(Plan.fulfillment == "download", or_(Plan.asset_id.is_(None), Course.id.is_not(None)))
    )
    if q.strip():
        statement = statement.where(or_(Product.name.contains(q.strip(), autoescape=True), Plan.name.contains(q.strip(), autoescape=True)))
    rows = await session.execute(statement.order_by(Product.name, Plan.id).offset(offset).limit(51))
    return [
        {"plan_id": plan, "plan_name": name, "product_name": product, "course_id": course, "is_published": published}
        for plan, name, product, course, published in rows
    ]


def editor(course: Course) -> dict:
    return {
        **courses.summary(course), "expected_revision": course.revision, "is_published": course.is_published,
        "chapters": course.chapters, "assessment": course.assessment,
    }


@admin.get("/offers/{plan_id}")
async def course_editor(plan_id: str, session: DB, staff: Staff):
    course = await session.scalar(select(Course).where(Course.plan_id == plan_id))
    return editor(course) if course else None


@admin.put("/offers/{plan_id}")
async def save_course(plan_id: str, payload: CourseIn, session: DB, staff: Staff):
    if session.get_bind().dialect.name == "sqlite":
        await session.execute(update(Plan).where(Plan.id == plan_id).values(sort_order=Plan.sort_order))
    plan = await session.get(Plan, plan_id, with_for_update=True)
    if not plan or plan.fulfillment != "download" or "download" not in get_settings().store.commerce.fulfillments:
        raise HTTPException(404, "برای دوره، گزینهٔ فروش دانلودی انتخاب کنید")
    if plan.asset_id:
        raise HTTPException(409, "این گزینهٔ فروش فایل قابل‌دانلود دارد. برای دوره از گزینه‌ای دیگر استفاده کنید")
    course = await session.scalar(select(Course).where(Course.plan_id == plan_id).with_for_update())
    if (course.revision if course else 0) != payload.expected_revision:
        raise HTTPException(409, "نسخهٔ دوره تغییر کرده است. صفحه را تازه‌سازی کنید")
    lessons = [lesson for chapter in payload.chapters for lesson in chapter.lessons]
    if course and not lessons and await session.scalar(
        select(OrderLine.id).where(OrderLine.course_id == course.id).limit(1)
    ):
        raise HTTPException(409, "برای حفظ دسترسی خریداران، دوره باید دست‌کم یک درس داشته باشد")
    file_ids = {key for lesson in lessons for key in [lesson.video_id, lesson.caption_id, *lesson.resources] if key}
    files = await media_files(session, file_ids)
    if files.keys() != file_ids:
        raise HTTPException(422, "یک یا چند فایل در فضای ذخیره‌سازی پیدا نشد")
    if any(lesson.video_id and files[lesson.video_id].content_type not in courses.VIDEO_TYPES for lesson in lessons):
        raise HTTPException(422, "ویدئوی MP4 یا WebM بارگذاری کنید")
    if any(lesson.caption_id and files[lesson.caption_id].content_type != "text/vtt" for lesson in lessons):
        raise HTTPException(422, "زیرنویس WebVTT بارگذاری کنید")
    previous_published = bool(course and course.is_published)
    if not course:
        course = Course(plan_id=plan_id, revision=0)
        session.add(course)
    for name, value in payload.model_dump(exclude={"expected_revision"}).items():
        setattr(course, name, value)
    course.revision += 1
    await session.flush()
    # Keep buyer alerts on the shared queue when a draft becomes available.
    if course.is_published and not previous_published and plan.is_active:
        await _notify_restock(session, plan, 1)
    audit.log(session, staff.id, "course_saved", entity="course", entity_id=course.id, meta={"revision": course.revision})
    await session.commit()
    return editor(course)


@admin.get("/{course_id}/enrollments")
async def enrollments(course_id: str, session: DB, staff: EnrollmentStaff, offset: Offset = 0):
    await courses.get_course(session, course_id)
    records = courses.purchases().where(OrderLine.course_id == course_id).subquery()
    buyers = select(records.c.user_id).distinct().order_by(records.c.user_id).offset(offset).limit(51).subquery()
    result: dict[str, dict] = {}
    dates: dict[str, list] = defaultdict(list)
    rows = await session.execute(
        select(User.id, User.first_name, CourseEnrollment.blocked, records.c.expires_at)
        .join(buyers, buyers.c.user_id == User.id)
        .join(records, records.c.user_id == User.id)
        .outerjoin(
            CourseEnrollment, (CourseEnrollment.course_id == course_id) & (CourseEnrollment.user_id == User.id)
        ).order_by(User.id)
    )
    for user_id, name, blocked, expires_at in rows:
        dates[user_id].append(expires_at)
        result[user_id] = {"user_id": user_id, "student_name": name, "blocked": bool(blocked)}
    return [{**row, "expires_at": courses.expiry(dates[key])} for key, row in result.items()]


@admin.put("/{course_id}/enrollments/{user_id}")
async def set_blocked(course_id: str, user_id: str, payload: EnrollmentIn, session: DB, staff: EnrollmentStaff):
    await courses.get_course(session, course_id)
    user = await session.get(User, user_id)
    if not user:
        raise HTTPException(404, "ثبت‌نام دانشجو پیدا نشد")
    await serial_student(session, user)
    if not (
        await session.execute(courses.purchases().where(Order.user_id == user_id, OrderLine.course_id == course_id).limit(1))
    ).first():
        raise HTTPException(404, "ثبت‌نام دانشجو پیدا نشد")
    row = await session.get(CourseEnrollment, (course_id, user_id))
    if not row:
        row = CourseEnrollment(course_id=course_id, user_id=user_id)
        session.add(row)
    row.blocked, row.updated_at = payload.blocked, utcnow()
    audit.log(session, staff.id, "course_access_updated", entity="course", entity_id=course_id, meta={
        "user_id": user_id, "blocked": row.blocked,
    })
    await session.commit()
    return {"blocked": row.blocked}


@admin.get("/{course_id}/feedback")
async def feedback(course_id: str, session: DB, staff: Staff, offset: Offset = 0):
    await courses.get_course(session, course_id)
    questions = await session.scalars(
        select(CourseQuestion).where(CourseQuestion.course_id == course_id)
        .order_by(CourseQuestion.created_at.desc(), CourseQuestion.id).offset(offset).limit(51)
    )
    reviews = await session.scalars(
        select(CourseReview).where(CourseReview.course_id == course_id)
        .order_by(CourseReview.created_at.desc(), CourseReview.user_id).offset(offset).limit(51)
    )
    return {
        "questions": [{"id": row.id, "body": row.body, "answer": row.answer, "status": row.status} for row in questions],
        "reviews": [{"id": row.user_id, "body": row.body, "rating": row.rating, "status": row.status} for row in reviews],
    }


@admin.put("/{course_id}/questions/{question_id}")
async def moderate_question(course_id: str, question_id: str, payload: ModerationIn, session: DB, staff: Staff):
    row = await session.get(CourseQuestion, question_id, with_for_update=True)
    if not row or row.course_id != course_id:
        raise HTTPException(404, "پرسش پیدا نشد")
    row.status, row.answer = payload.status, payload.answer
    audit.log(session, staff.id, "course_question_moderated", entity="course_question", entity_id=row.id)
    await session.commit()
    return {"status": row.status}


@admin.put("/{course_id}/reviews/{user_id}")
async def moderate_review(course_id: str, user_id: str, payload: ModerationIn, session: DB, staff: Staff):
    row = await session.get(CourseReview, (course_id, user_id), with_for_update=True)
    if not row:
        raise HTTPException(404, "دیدگاه پیدا نشد")
    row.status = payload.status
    audit.log(session, staff.id, "course_review_moderated", entity="course", entity_id=course_id, meta={"user_id": user_id})
    await session.commit()
    return {"status": row.status}


router.include_router(account)
router.include_router(admin)
