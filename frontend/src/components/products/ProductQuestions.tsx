"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/Button";
import { Textarea } from "@/components/ui/Input";
import { apiFetch, ApiError } from "@/lib/api";
import { productExperiencePath, type Question } from "@/lib/experience";
import { english } from "@/lib/store";

export function ProductQuestions({ slug, initial, signedIn }: {
  slug: string;
  initial: Question[];
  signedIn: boolean;
}) {
  const [items, setItems] = useState(initial);
  const [more, setMore] = useState(initial.length === 10);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const path = productExperiencePath(slug) + "/questions";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setStatus("");
    try {
      await apiFetch<Question>(path, { method: "POST", body: JSON.stringify({ question }) });
      setQuestion("");
      setStatus(english ? "Your question is awaiting a response." : "پرسش شما ثبت شد و در انتظار پاسخ فروشگاه است.");
    } catch (problem) {
      setError(problem instanceof ApiError ? problem.message : (english ? "Unable to submit the question." : "ثبت پرسش ناموفق بود."));
    } finally { setBusy(false); }
  }

  async function loadMore() {
    setBusy(true);
    setError("");
    try {
      const next = await apiFetch<Question[]>(path + "?offset=" + items.length);
      setItems(current => [...current, ...next.filter(item => !current.some(row => row.id === item.id))]);
      setMore(next.length === 10);
    } catch {
      setError(english ? "Unable to load questions." : "دریافت پرسش‌ها ناموفق بود.");
    } finally { setBusy(false); }
  }

  return <section aria-labelledby="questions-title" className="space-y-4">
    <h2 id="questions-title" className="text-xl font-bold">{english ? "Questions and answers" : "پرسش و پاسخ"}</h2>
    {!items.length && <p className="text-sm text-ink-muted">
      {english ? "There are no published answers yet." : "هنوز پاسخی برای این محصول منتشر نشده است."}
    </p>}
    {items.map(item => <article key={item.id} className="surface rounded-2xl p-4">
      <h3 className="break-words text-base font-semibold">{item.question}</h3>
      <p className="mt-2 whitespace-pre-wrap break-words leading-7 text-ink-muted">
        <strong className="text-ink">{english ? "Store response" : "پاسخ فروشگاه"}</strong>{" · "}{item.answer}
      </p>
    </article>)}
    {more && <Button size="sm" variant="secondary" loading={busy} onClick={loadMore}>
      {english ? "See more answers" : "پاسخ‌های بیشتر"}
    </Button>}
    {signedIn ? <form onSubmit={submit} className="max-w-2xl space-y-3">
      <Textarea label={english ? "Your question about this product" : "پرسش شما درباره این محصول"}
        name="product-question" value={question} onChange={event => setQuestion(event.target.value)}
        required minLength={5} maxLength={500} rows={3} />
      <Button size="sm" type="submit" loading={busy} disabled={question.trim().length < 5}>
        {english ? "Ask a question" : "ثبت پرسش"}
      </Button>
    </form> : <Link className="text-ice underline underline-offset-4" href={"/login?next=" + encodeURIComponent("/products/" + slug)}>
      {english ? "Sign in to ask a question" : "ورود برای ثبت پرسش"}
    </Link>}
    {status && <p role="status">{status}</p>}
    {error && <p role="alert" className="text-sm text-rose">{error}</p>}
  </section>;
}
