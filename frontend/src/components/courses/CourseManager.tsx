"use client";

import { useEffect, useState, type FormEvent } from "react";

import { Dialog, Empty, Field, Loading, Pager } from "@/components/admin/MerchantUI";
import { FileUploader } from "@/components/digital/FileUploader";
import { apiFetch } from "@/lib/api";
import type { CourseDraft, CourseQuestion, CourseSummary, EditorLesson, EditorQuiz } from "@/lib/courses";
import { date, number } from "@/lib/store";

const root = "/admin/courses";
const message = (error: unknown) => error instanceof Error ? error.message : "درخواست انجام نشد";
const put = (value: unknown) => ({ method: "PUT", body: JSON.stringify(value) });
const oneQuestion = () => ({ prompt: "", options: ["", ""], correct: 0 });
const newQuiz = () => ({ passing_percent: 70, questions: [oneQuestion()] });

type Stored = { id: string; filename: string; content_type: string; size_bytes: number };
type Offer = { plan_id: string; plan_name: string; product_name: string; course_id: string | null; is_published: boolean | null };
type Saved = CourseDraft & CourseSummary;
type Enrollment = { user_id: string; student_name: string | null; blocked: boolean; expires_at: string | null };
type Review = { id: string; body: string; rating: number; status: string };
type Feedback = { questions: CourseQuestion[]; reviews: Review[] };

function MediaPicker({ title, accept, onClose, choose }: {
  title: string; accept: (file: Stored) => boolean; onClose: () => void; choose: (file: Stored) => void;
}) {
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [files, setFiles] = useState<Stored[]>();
  const [more, setMore] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const request = new AbortController();
    apiFetch<{ items: Stored[]; more: boolean }>("/admin/digital/files?" + new URLSearchParams({ query, page: String(page) }),
      { signal: request.signal })
      .then(result => { setFiles(result.items); setMore(result.more); })
      .catch(error => { if (!request.signal.aborted) setError(message(error)); });
    return () => request.abort();
  }, [page, query]);

  function selectFile(file: Stored) {
    if (!accept(file)) {
      setError("نوع فایل برای این بخش مناسب نیست");
      return;
    }
    choose(file);
  }

  return <Dialog title={title} onClose={onClose}>
    {error && <p role="alert">{error}</p>}
    <FileUploader onUploaded={selectFile}/>
    <Field label="جست‌وجوی فایل‌های بارگذاری‌شده">
      <input value={query} maxLength={120} onChange={event => { setQuery(event.target.value); setPage(1); }}/>
    </Field>
    {!files && <Loading/>}
    {!!files && !files.some(accept) && <Empty>فایل قابل انتخابی در این صفحه نیست.</Empty>}
    <ul className="space-y-2">{files?.filter(accept).map(file => <li key={file.id} className="m-between">
      <span className="break-all"><bdi>{file.filename}</bdi> · {number(file.size_bytes)} بایت</span>
      <button type="button" onClick={() => selectFile(file)}>انتخاب</button>
    </li>)}</ul>
    <Pager page={page} more={more} onChange={setPage}/>
  </Dialog>;
}

function QuizEditor({ title, value, change }: {
  title: string; value: EditorQuiz | null; change: (quiz: EditorQuiz | null) => void;
}) {
  if (!value) return <button type="button" onClick={() => change(newQuiz())}>افزودن {title}</button>;
  function updateQuestion(index: number, patch: Partial<EditorQuiz["questions"][number]>) {
    if (value) change({ ...value, questions: value.questions.map((q, i) => i === index ? { ...q, ...patch } : q) });
  }
  return <details className="rounded-lg border border-current/15 p-3">
    <summary className="cursor-pointer font-bold">{title}</summary>
    <div className="space-y-3">
      <Field label="درصد قبولی"><input type="number" min={1} max={100} value={value.passing_percent}
        onChange={event => change({ ...value, passing_percent: Number(event.target.value) })} required/></Field>
      {value.questions.map((question, index) => <fieldset className="m-card" key={index}>
        <legend>پرسش {number(index + 1)}</legend>
        <Field label="متن پرسش"><input required maxLength={500} value={question.prompt}
          onChange={event => updateQuestion(index, { prompt: event.target.value })}/></Field>
        {question.options.map((option, i) => <div key={i} className="m-row">
          <Field label={"گزینه " + number(i + 1)}><input required maxLength={200} value={option}
            onChange={event => updateQuestion(index, { options: question.options.map((text, j) => i === j ? event.target.value : text) })}/></Field>
          {question.options.length > 2 && <button type="button" aria-label={"حذف گزینه " + number(i + 1)}
            onClick={() => updateQuestion(index, {
              options: question.options.filter((_, j) => j !== i),
              correct: question.correct === i ? 0 : question.correct > i ? question.correct - 1 : question.correct,
            })}>حذف</button>}
        </div>)}
        <Field label="پاسخ درست"><select value={question.correct}
          onChange={event => updateQuestion(index, { correct: Number(event.target.value) })}>
          {question.options.map((_, i) => <option key={i} value={i}>{number(i + 1)}</option>)}
        </select></Field>
        <div className="m-row">
          {question.options.length < 8 && <button type="button"
            onClick={() => updateQuestion(index, { options: [...question.options, ""] })}>افزودن گزینه</button>}
          {value.questions.length > 1 && <button type="button"
            onClick={() => change({ ...value, questions: value.questions.filter((_, i) => i !== index) })}>حذف پرسش</button>}
        </div>
      </fieldset>)}
      <div className="m-row">
        {value.questions.length < 30 && <button type="button"
          onClick={() => change({ ...value, questions: [...value.questions, oneQuestion()] })}>افزودن پرسش</button>}
        <button type="button" onClick={() => change(null)}>حذف {title}</button>
      </div>
    </div>
  </details>;
}

const initialLesson = (): EditorLesson => ({
  id: crypto.randomUUID(), title: "", body: "", duration_seconds: 0, preview: false,
  video_id: null, caption_id: null, quiz: null, resources: [],
});

function LessonForm({ lesson, update, remove }: { lesson: EditorLesson; update: (next: EditorLesson) => void; remove: () => void }) {
  const [choose, setChoose] = useState<"video" | "caption" | "resource">();
  const [filenames, setFilenames] = useState<Record<string, string>>({});
  const patch = (change: Partial<EditorLesson>) => update({ ...lesson, ...change });
  const accept = (file: Stored) => choose === "video" ? ["video/mp4", "video/webm"].includes(file.content_type)
    : choose === "caption" ? file.content_type === "text/vtt"
    : ![lesson.video_id, lesson.caption_id, ...lesson.resources].includes(file.id);

  return <details className="m-card">
    <summary className="cursor-pointer font-bold">{lesson.title || "درس جدید"}</summary>
    <Field label="عنوان درس"><input required maxLength={120} value={lesson.title}
      onChange={event => patch({ title: event.target.value })}/></Field>
    <Field label="متن درس"><textarea rows={5} maxLength={16000} value={lesson.body}
      onChange={event => patch({ body: event.target.value })}/></Field>
    <label className="m-row"><input type="checkbox" checked={lesson.preview}
      onChange={event => patch({ preview: event.target.checked })}/> پیش‌نمایش عمومی متن و ویدئو</label>
    <div className="m-row">
      <button type="button" onClick={() => setChoose("video")}>{lesson.video_id ? "جایگزینی ویدئو" : "افزودن ویدئو"}</button>
      {lesson.video_id && <>
        <span className="break-all"><bdi>{filenames[lesson.video_id] ?? lesson.video_id}</bdi></span>
        <button type="button" onClick={() => patch({ video_id: null, caption_id: null, duration_seconds: 0 })}>حذف ویدئو</button>
      </>}
    </div>
    {lesson.video_id && <>
      <Field label="مدت ویدئو به ثانیه"><input type="number" min={1} max={86400} value={lesson.duration_seconds || ""}
        required onChange={event => patch({ duration_seconds: Number(event.target.value) })}/></Field>
      <div className="m-row">
        <button type="button" onClick={() => setChoose("caption")}>{lesson.caption_id ? "جایگزینی زیرنویس" : "افزودن زیرنویس"}</button>
        {lesson.caption_id && <button type="button" onClick={() => patch({ caption_id: null })}>حذف زیرنویس</button>}
      </div>
    </>}
    <ul className="space-y-2">{lesson.resources.map(id => <li className="m-row" key={id}>
      <span className="break-all"><bdi>{filenames[id] ?? id}</bdi></span>
      <button type="button" onClick={() => patch({ resources: lesson.resources.filter(key => key !== id) })}>حذف منبع</button>
    </li>)}</ul>
    {lesson.resources.length < 12 && <button type="button" onClick={() => setChoose("resource")}>افزودن منبع دانلودی</button>}
    <QuizEditor title="آزمون درس" value={lesson.quiz} change={quiz => patch({ quiz })}/>
    <button type="button" onClick={remove}>حذف درس</button>
    {choose && <MediaPicker title={choose === "video" ? "ویدئوی درس" : choose === "caption" ? "زیرنویس درس" : "منبع دانلودی"}
      onClose={() => setChoose(undefined)} accept={accept} choose={file => {
        setFilenames(rows => ({ ...rows, [file.id]: file.filename }));
        if (choose === "video") patch({ video_id: file.id });
        else if (choose === "caption") patch({ caption_id: file.id });
        else patch({ resources: [...lesson.resources, file.id] });
        setChoose(undefined);
      }}/>}
  </details>;
}

function CourseEditor({ offer, onSaved }: { offer: Offer; onSaved: (saved: Saved) => void }) {
  const [draft, setDraft] = useState<CourseDraft>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const path = root + "/offers/" + offer.plan_id;

  useEffect(() => {
    const request = new AbortController();
    apiFetch<Saved | null>(path, { signal: request.signal })
      .then(saved => {
        if (saved) {
          const { id: _id, plan_id: _plan, ...record } = saved;
          setDraft(record);
        } else {
          setDraft({
            expected_revision: 0, title: offer.product_name, instructor: "", instructor_bio: "",
            access_days: 0, is_published: false, chapters: [], assessment: null,
          });
        }
      })
      .catch(reason => { if (!request.signal.aborted) setError(message(reason)); });
    return () => request.abort();
  }, [offer.product_name, path]);

  if (!draft) return error ? <p role="alert">{error}</p> : <Loading/>;
  const patch = (values: Partial<CourseDraft>) => setDraft(current => current && ({ ...current, ...values }));
  const updateChapter = (index: number, values: Partial<CourseDraft["chapters"][number]>) =>
    patch({ chapters: draft.chapters.map((chapter, i) => i === index ? { ...chapter, ...values } : chapter) });

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const saved = await apiFetch<Saved>(path, put(draft));
      const { id: _id, plan_id: _plan, ...record } = saved;
      setDraft(record);
      onSaved(saved);
      setNotice("دوره ذخیره شد");
    } catch (reason) {
      setError(message(reason));
    } finally {
      setSaving(false);
    }
  }

  return <form className="m-card" onSubmit={save} noValidate>
    <h3>{offer.product_name} · {offer.plan_name}</h3>
    <Field label="عنوان دوره"><input required maxLength={120} value={draft.title}
      onChange={event => patch({ title: event.target.value })}/></Field>
    <Field label="نام مدرس"><input required maxLength={120} value={draft.instructor}
      onChange={event => patch({ instructor: event.target.value })}/></Field>
    <Field label="معرفی مدرس"><textarea rows={3} maxLength={2800} value={draft.instructor_bio}
      onChange={event => patch({ instructor_bio: event.target.value })}/></Field>
    <Field label="مدت دسترسی به روز (صفر برای دسترسی دائمی)">
      <input type="number" required min={0} max={36500} value={draft.access_days}
        onChange={event => patch({ access_days: Number(event.target.value) })}/>
    </Field>
    {draft.chapters.map((chapter, index) => <fieldset className="m-card" key={index}>
      <legend>فصل {number(index + 1)}</legend>
      <Field label="عنوان فصل"><input required maxLength={120} value={chapter.title}
        onChange={event => updateChapter(index, { title: event.target.value })}/></Field>
      {chapter.lessons.map((lesson, i) => <LessonForm key={lesson.id} lesson={lesson}
        update={next => updateChapter(index, { lessons: chapter.lessons.map((row, j) => i === j ? next : row) })}
        remove={() => updateChapter(index, { lessons: chapter.lessons.filter(row => row.id !== lesson.id) })}/>)}
      <div className="m-row">
        <button type="button" onClick={() => updateChapter(index, { lessons: [...chapter.lessons, initialLesson()] })}
          disabled={chapter.lessons.length >= 40}>افزودن درس</button>
        <button type="button" onClick={() => patch({ chapters: draft.chapters.filter((_, i) => i !== index) })}>حذف فصل</button>
      </div>
    </fieldset>)}
    <button type="button" onClick={() => patch({ chapters: [...draft.chapters, { title: "", lessons: [initialLesson()] }] })}
      disabled={draft.chapters.length >= 32}>افزودن فصل</button>
    <QuizEditor title="ارزیابی پایانی" value={draft.assessment} change={assessment => patch({ assessment })}/>
    <label className="m-row"><input type="checkbox" checked={draft.is_published}
      onChange={event => patch({ is_published: event.target.checked })}/> انتشار و فعال کردن فروش</label>
    <button type="submit" className="m-primary" disabled={saving}>ذخیرهٔ دوره</button>
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
  </form>;
}

function CourseOperations({ id, canManageEnrollments }: { id: string; canManageEnrollments: boolean }) {
  const [kind, setKind] = useState<"feedback" | "enrollments">("feedback");
  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);
  const [enrollments, setEnrollments] = useState<Enrollment[]>();
  const [feedback, setFeedback] = useState<Feedback>();
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const path = root + "/" + id;

  useEffect(() => {
    const request = new AbortController();
    const url = path + "/" + kind + "?offset=" + (page - 1) * 50;
    if (kind === "enrollments") {
      apiFetch<Enrollment[]>(url, { signal: request.signal }).then(setEnrollments)
        .catch(reason => { if (!request.signal.aborted) setError(message(reason)); });
    } else {
      apiFetch<Feedback>(url, { signal: request.signal }).then(setFeedback)
        .catch(reason => { if (!request.signal.aborted) setError(message(reason)); });
    }
    return () => request.abort();
  }, [path, kind, page, revision]);

  async function edit(suffix: string, value: unknown) {
    setBusy(true);
    setError("");
    try {
      await apiFetch(path + suffix, put(value));
      setRevision(value => value + 1);
    } catch (reason) {
      setError(message(reason));
    } finally {
      setBusy(false);
    }
  }

  return <section className="m-card" aria-label="مدیریت دوره">
    {canManageEnrollments && <Field label="بخش مدیریت"><select value={kind} onChange={event => {
      setKind(event.target.value === "enrollments" ? "enrollments" : "feedback"); setPage(1); setError("");
    }}><option value="feedback">پرسش‌ها و دیدگاه‌ها</option><option value="enrollments">ثبت‌نام دانشجویان</option></select></Field>}
    {kind === "enrollments" && <>
      {!enrollments && !error && <Loading/>}
      {enrollments?.length === 0 && <Empty>ثبت‌نام پرداخت‌شده‌ای برای دوره وجود ندارد.</Empty>}
      {enrollments?.slice(0, 50).map(row => <article className="m-card" key={row.user_id}>
        <h3>{row.student_name || "دانشجو"}</h3>
        <p><bdi>{row.user_id}</bdi></p>
        <p>{row.expires_at ? date(row.expires_at) : "دسترسی دائمی"}{row.blocked && " · دسترسی متوقف است"}</p>
        <button type="button" disabled={busy} onClick={() => edit("/enrollments/" + row.user_id, { blocked: !row.blocked })}>
          {row.blocked ? "بازگردانی دسترسی" : "توقف دسترسی"}
        </button>
      </article>)}
    </>}
    {kind === "feedback" && <>
      {!feedback && !error && <Loading/>}
      {feedback && !feedback.questions.length && !feedback.reviews.length && <Empty>پرسش یا دیدگاهی ثبت نشده است.</Empty>}
      {feedback?.questions.slice(0, 50).map(row => <article className="m-card" key={row.id}>
        <h3>پرسش دانشجو</h3><p className="whitespace-pre-wrap">{row.body}</p>
        <Field label="پاسخ مدرس"><textarea maxLength={3000} value={answers[row.id] ?? row.answer}
          onChange={event => setAnswers(current => ({ ...current, [row.id]: event.target.value }))}/></Field>
        <div className="m-row">
          <button type="button" disabled={busy} onClick={() => edit("/questions/" + row.id, {
            status: "published", answer: answers[row.id] ?? row.answer,
          })}>{row.status === "published" ? "ذخیرهٔ پاسخ" : "انتشار پرسش"}</button>
          {row.status !== "hidden" && <button type="button" disabled={busy} onClick={() => edit("/questions/" + row.id,
            { status: "hidden", answer: answers[row.id] ?? row.answer })}>پنهان کردن</button>}
        </div>
      </article>)}
      {feedback?.reviews.slice(0, 50).map(row => <article className="m-card" key={row.id}>
        <h3>دیدگاه دانشجو · {number(row.rating)} از ۵</h3><p className="whitespace-pre-wrap">{row.body}</p>
        <button type="button" disabled={busy} onClick={() => edit("/reviews/" + row.id,
          { status: row.status === "published" ? "hidden" : "published" })}>
          {row.status === "published" ? "پنهان کردن دیدگاه" : "انتشار دیدگاه"}
        </button>
      </article>)}
    </>}
    {error && <p role="alert">{error}</p>}
    <Pager page={page} onChange={setPage} more={kind === "enrollments" ? (enrollments?.length ?? 0) > 50
      : Math.max(feedback?.questions.length ?? 0, feedback?.reviews.length ?? 0) > 50}/>
  </section>;
}

export default function CourseManager({ canManageEnrollments = false }: { canManageEnrollments?: boolean }) {
  const [offers, setOffers] = useState<Offer[]>();
  const [selected, setSelected] = useState<Offer>();
  const [error, setError] = useState("");
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState("");

  useEffect(() => {
    const request = new AbortController();
    apiFetch<Offer[]>(root + "?" + new URLSearchParams({ offset: String((page - 1) * 50), q: query }),
      { signal: request.signal }).then(setOffers)
      .catch(reason => { if (!request.signal.aborted) setError(message(reason)); });
    return () => request.abort();
  }, [page, query]);

  return <section className="space-y-4" dir="rtl">
    <div className="m-card">
      <h2>مدیریت دوره‌های آموزشی</h2>
      <Field label="جست‌وجوی محصول یا گزینهٔ فروش دانلودی">
        <input value={query} maxLength={120} onChange={event => { setQuery(event.target.value); setPage(1); }}/>
      </Field>
      {offers && (offers.length ? <ul className="space-y-2">{offers.slice(0, 50).map(offer =>
        <li key={offer.plan_id}><button type="button" aria-pressed={selected?.plan_id === offer.plan_id}
          onClick={() => setSelected(offer)}>{offer.product_name} · {offer.plan_name}
          {offer.course_id && (offer.is_published ? " · منتشرشده" : " · پیش‌نویس")}
        </button></li>)}</ul> : <Empty>ابتدا در کالاها یک گزینهٔ فروش دانلودی بدون فایل بسازید.</Empty>)}
      {!offers && !error && <Loading/>}
      {error && <p role="alert">{error}</p>}
      <Pager page={page} more={(offers?.length ?? 0) > 50} onChange={setPage}/>
    </div>
    {selected && <CourseEditor key={selected.plan_id} offer={selected} onSaved={saved => {
      const replacement = { ...selected, course_id: saved.id, is_published: saved.is_published };
      setSelected(replacement);
      setOffers(rows => rows?.map(row => row.plan_id === selected.plan_id ? replacement : row));
    }}/>}
    {selected?.course_id && <CourseOperations key={selected.course_id}
      id={selected.course_id} canManageEnrollments={canManageEnrollments}/>}
  </section>;
}
