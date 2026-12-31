"use client";

import Link from "next/link";
import { useRef, useState, type FormEvent, type SyntheticEvent } from "react";

import { Markdown } from "@/components/blog/Markdown";
import { apiFetch } from "@/lib/api";
import { courseMediaUrl, type ClassroomCourse, type CourseQuestion, type Quiz, type StudentLesson } from "@/lib/courses";
import { date, number } from "@/lib/store";

const fieldClass = "w-full rounded-lg border border-current/20 bg-[var(--surface-2)] p-2.5";
const buttonClass = "min-h-11 rounded-lg bg-ice/15 px-4 py-2 font-semibold text-ice hover:bg-ice/25";
const errorText = (error: unknown) => error instanceof Error ? error.message : "درخواست انجام نشد";

function QuizForm({ quiz, path, revision }: { quiz: Quiz; path: string; revision: number }) {
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setMessage("");
    setError("");
    try {
      const score = await apiFetch<{ correct: number; total: number; passed: boolean }>(path, {
        method: "POST",
        body: JSON.stringify({ expected_revision: revision, answers: quiz.questions.map((_, i) => Number(form.get(String(i)))) }),
      });
      setMessage(`${number(score.correct)} از ${number(score.total)} پاسخ درست · ${score.passed ? "قبول" : "نیاز به تلاش دوباره"}`);
    } catch (reason) {
      setError(errorText(reason));
    } finally {
      setBusy(false);
    }
  }

  return <form className="space-y-4" onSubmit={submit}>
    <p>حد نصاب قبولی {number(quiz.passing_percent)}٪</p>
    {quiz.questions.map((question, index) => <fieldset key={index} className="space-y-2 rounded-lg border border-current/20 p-3">
      <legend className="px-1 font-semibold">{question.prompt}</legend>
      {question.options.map((option, position) => <label key={position} className="flex items-center gap-2">
        <input type="radio" name={String(index)} value={position} required/> {option}
      </label>)}
    </fieldset>)}
    <button className={buttonClass} type="submit" disabled={busy}>ثبت پاسخ‌ها</button>
    {message && <p role="status">{message}</p>}
    {error && <p role="alert">{error}</p>}
  </form>;
}

function LessonReader({ course, lesson, onProgress }: {
  course: ClassroomCourse;
  lesson: StudentLesson;
  onProgress: (id: string, value: { playback_seconds: number; completed: boolean }) => void;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const lastSaved = useRef(lesson.playback_seconds);
  const lastRequest = useRef<Promise<void>>(Promise.resolve());
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const path = "/account/courses/" + course.id;
  const clip = (seconds: number) => Math.min(lesson.duration_seconds, Math.floor(seconds));

  function writeProgress(seconds?: number, completed = false) {
    const request = lastRequest.current.catch(() => {}).then(async () => {
      const progress = await apiFetch<{ playback_seconds: number; completed: boolean }>(
        path + "/lessons/" + lesson.id + "/progress", {
        method: "PUT",
        body: JSON.stringify({ expected_revision: course.revision, completed, playback_seconds: seconds }),
      });
      onProgress(lesson.id, progress);
    });
    lastRequest.current = request;
    return request;
  }

  function checkpoint(event: SyntheticEvent<HTMLVideoElement>, force = false) {
    const seconds = clip(event.currentTarget.currentTime);
    if (seconds === lastSaved.current || (!force && Math.abs(seconds - lastSaved.current) < 15)) return;
    lastSaved.current = seconds;
    writeProgress(seconds).catch(reason => {
      if (lastSaved.current === seconds) lastSaved.current = lesson.playback_seconds;
      setError(errorText(reason));
    });
  }

  async function complete() {
    setError("");
    setBusy(true);
    try {
      await writeProgress(video.current ? clip(video.current.currentTime) : undefined, true);
    } catch (reason) {
      setError(errorText(reason));
    } finally {
      setBusy(false);
    }
  }

  return <article className="space-y-5 rounded-xl border border-current/15 bg-[var(--surface-1)] p-4 sm:p-6">
    <h2 className="text-xl font-bold">{lesson.title}</h2>
    {lesson.video_id && <video className="w-full rounded-lg bg-black" ref={video} controls preload="metadata"
      aria-label={lesson.title} src={courseMediaUrl(course.id, lesson.id, lesson.video_id)}
      onLoadedMetadata={event => {
        event.currentTarget.currentTime = Math.min(lesson.playback_seconds, event.currentTarget.duration || 0);
      }} onTimeUpdate={checkpoint} onPause={event => checkpoint(event, true)} onEnded={event => checkpoint(event, true)}>
      {lesson.caption_id && <track kind="captions" label="فارسی" srcLang="fa"
        src={courseMediaUrl(course.id, lesson.id, lesson.caption_id)}/>}
    </video>}
    {lesson.body && <Markdown content={lesson.body}/>}
    {lesson.resources.length > 0 && <section>
      <h3 className="font-bold">منابع دانلودی</h3>
      <ul className="mt-2 space-y-2">{lesson.resources.map(resource => <li key={resource.id}>
        <a className="text-ice underline" href={courseMediaUrl(course.id, lesson.id, resource.id)} download>
          <bdi>{resource.filename}</bdi>
        </a>
      </li>)}</ul>
    </section>}
    {lesson.quiz && <section className="space-y-3">
      <h3 className="font-bold">آزمون درس</h3>
      <QuizForm quiz={lesson.quiz} revision={course.revision} path={path + "/quizzes/" + lesson.id}/>
    </section>}
    <button className={buttonClass} type="button" disabled={busy || lesson.completed} onClick={complete}>
      {lesson.completed ? "درس تکمیل شد" : "علامت‌گذاری درس به‌عنوان تکمیل‌شده"}
    </button>
    {error && <p role="alert">{error}</p>}
  </article>;
}

function Feedback({ courseId, initial }: { courseId: string; initial: CourseQuestion[] }) {
  const [questions, setQuestions] = useState(initial);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const path = "/account/courses/" + courseId;

  async function submit(event: FormEvent<HTMLFormElement>, review: boolean) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (review) {
        await apiFetch(path + "/review", {
          method: "PUT",
          body: JSON.stringify({ body: data.get("body"), rating: Number(data.get("rating")) }),
        });
        setNotice("دیدگاه برای بررسی مدرس ثبت شد");
      } else {
        const item = await apiFetch<CourseQuestion>(path + "/questions", {
          method: "POST", body: JSON.stringify({ body: data.get("body") }),
        });
        setQuestions(rows => [item, ...rows]);
        setNotice("پرسش برای بررسی مدرس ثبت شد");
      }
      form.reset();
    } catch (reason) {
      setError(errorText(reason));
    } finally {
      setBusy(false);
    }
  }

  return <section className="space-y-4">
    <details className="rounded-lg border border-current/15 p-4">
      <summary className="cursor-pointer font-bold">پرسش‌ها و پاسخ‌های دوره</summary>
      <ul className="my-4 space-y-3">{questions.map(question => <li key={question.id} className="rounded-lg bg-[var(--surface-2)] p-3">
        <p className="whitespace-pre-wrap">{question.body}</p>
        {question.answer && <p className="mt-1 whitespace-pre-wrap">پاسخ مدرس · {question.answer}</p>}
        {question.status === "pending" && <small>در انتظار بررسی</small>}
      </li>)}</ul>
      <form className="space-y-2" onSubmit={event => submit(event, false)}>
        <label className="block">پرسش<textarea className={fieldClass} name="body" minLength={5} maxLength={1000} required/></label>
        <button className={buttonClass} type="submit" disabled={busy}>ارسال پرسش</button>
      </form>
    </details>
    <details className="rounded-lg border border-current/15 p-4">
      <summary className="cursor-pointer font-bold">ثبت دیدگاه دوره</summary>
      <form className="mt-4 space-y-2" onSubmit={event => submit(event, true)}>
        <label className="block">امتیاز <select className={fieldClass} name="rating" defaultValue="5">
          {[5, 4, 3, 2, 1].map(score => <option key={score} value={score}>{number(score)} از ۵</option>)}
        </select></label>
        <label className="block">دیدگاه<textarea name="body" className={fieldClass} minLength={5} maxLength={1500} required/></label>
        <button className={buttonClass} type="submit" disabled={busy}>ارسال دیدگاه</button>
      </form>
    </details>
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error}</p>}
  </section>;
}

export function Classroom({ course }: { course: ClassroomCourse }) {
  const lessons = course.chapters.flatMap(chapter => chapter.lessons);
  const [selected, setSelected] = useState(lessons.find(lesson => !lesson.completed)?.id ?? lessons[0]?.id);
  const [complete, setComplete] = useState(() => new Set(lessons.filter(lesson => lesson.completed).map(lesson => lesson.id)));
  const [positions, setPositions] = useState<Record<string, number>>({});
  const [certificateError, setCertificateError] = useState("");
  const [issuing, setIssuing] = useState(false);
  const [certificate, setCertificate] = useState(false);
  const lesson = lessons.find(row => row.id === selected);
  const path = "/account/courses/" + course.id;

  async function issue() {
    setCertificateError("");
    setIssuing(true);
    try {
      await apiFetch(path + "/certificate", { method: "POST" });
      setCertificate(true);
    } catch (reason) {
      setCertificateError(errorText(reason));
    } finally {
      setIssuing(false);
    }
  }

  return <div dir="rtl" className="space-y-5">
    <header className="space-y-2">
      <Link href="/dashboard/courses" className="text-ice underline">دوره‌های من</Link>
      <h1 className="text-2xl font-bold">{course.title}</h1>
      <p>{course.instructor} · {course.expires_at ? "مهلت دسترسی تا " + date(course.expires_at) : "دسترسی دائمی"}</p>
      <p aria-live="polite">{number(complete.size)} از {number(lessons.length)} درس تکمیل شده</p>
      {lessons.length > 0 && <progress className="w-full" aria-label="پیشرفت دوره" value={complete.size} max={lessons.length}/>}
    </header>
    <div className="grid gap-4 xl:grid-cols-[minmax(12rem,1fr)_minmax(0,3fr)]">
      <nav className="space-y-4 rounded-xl border border-current/15 p-4" aria-label="درس‌های دوره">
        {course.chapters.map((chapter, index) => <section key={index} className="space-y-1">
          <h2 className="font-bold">{chapter.title}</h2>
          {chapter.lessons.map(row => <button key={row.id} type="button" aria-current={row.id === selected ? "true" : undefined}
            className={`min-h-11 w-full rounded-lg px-2 py-1 text-start ${row.id === selected ? "bg-ice/15 font-semibold" : ""}`}
            onClick={() => setSelected(row.id)}>
            {row.title}{complete.has(row.id) && <span className="mr-2 text-ice">✓</span>}
          </button>)}
        </section>)}
      </nav>
      {lesson && <LessonReader key={lesson.id} course={course} lesson={{
        ...lesson, completed: complete.has(lesson.id), playback_seconds: positions[lesson.id] ?? lesson.playback_seconds,
      }} onProgress={(id, value) => {
        setPositions(previous => ({ ...previous, [id]: value.playback_seconds }));
        if (value.completed) setComplete(previous => new Set(previous).add(id));
      }}/>}
    </div>
    {course.assessment && <details className="rounded-lg border border-current/15 p-4">
      <summary className="mb-3 cursor-pointer font-bold">ارزیابی پایانی</summary>
      <QuizForm quiz={course.assessment} path={path + "/quizzes/__assessment__"} revision={course.revision}/>
    </details>}
    <section className="space-y-2">
      {certificate
        ? <Link className="text-ice underline" href={"/dashboard/courses/" + course.id + "/certificate"}>نمایش گواهینامه</Link>
        : <button className={buttonClass} type="button" onClick={issue} disabled={issuing || complete.size !== lessons.length}>
          دریافت گواهینامهٔ پایان دوره
        </button>}
      {certificateError && <p role="alert">{certificateError}</p>}
    </section>
    <Feedback courseId={course.id} initial={course.questions}/>
  </div>;
}
