"""Validated course editor and student request contracts."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Title = Annotated[str, StringConstraints(min_length=1, max_length=120)]
LessonId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,35}$")]
FileId = Annotated[str, StringConstraints(min_length=1, max_length=36)]


class CourseInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class QuizQuestion(CourseInput):
    prompt: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    options: list[Annotated[str, StringConstraints(min_length=1, max_length=200)]] = Field(min_length=2, max_length=8)
    correct: int = Field(strict=True, ge=0, le=7)

    @model_validator(mode="after")
    def valid_choices(self):
        if self.correct >= len(self.options) or len(self.options) != len(set(self.options)):
            raise ValueError("گزینه‌های یکتا و پاسخ صحیح را تعیین کنید")
        return self


class Quiz(CourseInput):
    passing_percent: int = Field(default=70, strict=True, ge=1, le=100)
    questions: list[QuizQuestion] = Field(min_length=1, max_length=30)


class Lesson(CourseInput):
    id: LessonId
    title: Title
    body: str = Field(default="", max_length=16000)
    video_id: FileId | None = None
    caption_id: FileId | None = None
    duration_seconds: int = Field(default=0, strict=True, ge=0, le=86400)
    resources: list[FileId] = Field(default_factory=list, max_length=12)
    preview: bool = False
    quiz: Quiz | None = None

    @model_validator(mode="after")
    def valid_media(self):
        if not (self.body or self.video_id or self.resources or self.quiz):
            raise ValueError("برای درس، محتوا، فایل یا آزمون ثبت کنید")
        if self.video_id and not self.duration_seconds:
            raise ValueError("مدت ویدئو را به ثانیه وارد کنید")
        if not self.video_id and (self.duration_seconds or self.caption_id):
            raise ValueError("زمان و زیرنویس به ویدئو نیاز دارد")
        media = [file for file in [self.video_id, self.caption_id, *self.resources] if file]
        if len(set(media)) != len(media):
            raise ValueError("فایل‌های یک درس باید یکتا باشند")
        return self


class Chapter(CourseInput):
    title: Title
    lessons: list[Lesson] = Field(min_length=1, max_length=40)


class CourseIn(CourseInput):
    expected_revision: int = Field(strict=True, ge=0)
    title: Title
    instructor: Title
    instructor_bio: str = Field(default="", max_length=2800)
    chapters: list[Chapter] = Field(default_factory=list, max_length=32)
    assessment: Quiz | None = None
    access_days: int = Field(default=0, strict=True, ge=0, le=36500)
    is_published: bool = False

    @model_validator(mode="after")
    def validate_curriculum(self):
        lessons = [lesson for chapter in self.chapters for lesson in chapter.lessons]
        if self.is_published and not lessons:
            raise ValueError("دورهٔ منتشرشده به دست‌کم یک درس نیاز دارد")
        if len(lessons) > 160 or len({lesson.id for lesson in lessons}) != len(lessons):
            raise ValueError("شناسه‌های درس باید یکتا باشند و سقف دوره ۱۶۰ درس است")
        if len(self.model_dump_json().encode()) > 750_000:
            raise ValueError("حجم متن برنامهٔ دوره بیش از حد مجاز است")
        return self


class ProgressIn(CourseInput):
    playback_seconds: int | None = Field(default=None, strict=True, ge=0, le=86400)
    completed: bool = False
    expected_revision: int = Field(strict=True, ge=1)


class AttemptIn(CourseInput):
    expected_revision: int = Field(strict=True, ge=1)
    answers: list[Annotated[int, Field(strict=True, ge=0, le=7)]] = Field(min_length=1, max_length=30)


class QuestionIn(CourseInput):
    body: str = Field(min_length=5, max_length=1000)


class ReviewIn(CourseInput):
    body: str = Field(min_length=5, max_length=1500)
    rating: int = Field(strict=True, ge=1, le=5)


class ModerationIn(CourseInput):
    status: Literal["published", "hidden"]
    answer: str = Field(default="", max_length=3000)


class EnrollmentIn(CourseInput):
    blocked: bool
