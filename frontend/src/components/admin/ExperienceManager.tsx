"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/Button";
import { Input, Textarea } from "@/components/ui/Input";
import { apiFetch, ApiError } from "@/lib/api";
import type { StaffQuestion } from "@/lib/experience";

const root = "/admin/experience";
const questionStates = [["pending", "در انتظار پاسخ"], ["published", "منتشرشده"], ["hidden", "پنهان"]] as const;
type Queue = typeof questionStates[number][0];
type ProductOption = { id: string; slug: string; name: string };
type Groups = Record<"related" | "complementary", string[]>;
const relationKinds = [["related", "محصول مرتبط"], ["complementary", "محصول مکمل"]] as const;
const emptyGroups: Groups = { related: [], complementary: [] };
const failure = (problem: unknown) => problem instanceof ApiError ? problem.message : "عملیات ناموفق بود.";

function QuestionQueue() {
  const [filter, setFilter] = useState<Queue>("pending");
  const [rows, setRows] = useState<StaffQuestion[]>([]);
  const [next, setNext] = useState(0);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [feedback, setFeedback] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");

  useEffect(() => {
    const request = new AbortController();
    apiFetch<StaffQuestion[]>(root + "/questions?status=" + filter, { signal: request.signal })
      .then(items => { setRows(items); setNext(items.length === 20 ? 20 : 0); })
      .catch(problem => { if (!request.signal.aborted) setError(failure(problem)); });
    return () => request.abort();
  }, [filter]);

  async function loadMore() {
    setBusy("more");
    setError("");
    try {
      const items = await apiFetch<StaffQuestion[]>(root + "/questions?status=" + filter + "&offset=" + next);
      setRows(current => [...current, ...items.filter(item => !current.some(row => row.id === item.id))]);
      setNext(items.length === 20 ? next + 20 : 0);
    } catch (problem) { setError(failure(problem)); }
    finally { setBusy(""); }
  }

  async function moderate(row: StaffQuestion, status: "published" | "hidden") {
    setBusy(row.id);
    setError("");
    setFeedback("");
    try {
      const modified = await apiFetch<StaffQuestion>(root + "/questions/" + encodeURIComponent(row.id), {
        method: "PUT", body: JSON.stringify({ status, answer: answers[row.id] ?? row.answer }),
      });
      setRows(items => status === filter
        ? items.map(item => item.id === row.id ? { ...item, ...modified } : item)
        : items.filter(item => item.id !== row.id));
      setNext(page => status !== filter && page ? page - 1 : page);
      setFeedback(status === "published" ? "پاسخ منتشر شد." : "پرسش پنهان شد.");
    } catch (problem) { setError(failure(problem)); }
    finally { setBusy(""); }
  }

  return <section aria-labelledby="questions-manager" className="space-y-4">
    <h2 id="questions-manager" className="font-bold">پرسش‌های محصولات</h2>
    <label className="flex items-center gap-3 text-sm">وضعیت پرسش‌ها
      <select className="field max-w-60" value={filter} disabled={!!busy} onChange={event => {
        setRows([]); setNext(0); setError(""); setFeedback(""); setFilter(event.target.value as Queue);
      }}>
        {questionStates.map(([value, name]) => <option key={value} value={value}>{name}</option>)}
      </select>
    </label>
    {rows.length === 0 && <p className="text-sm text-ink-muted">پرسشی در این فهرست نیست.</p>}
    {rows.map(row => <article key={row.id} className="surface space-y-3 rounded-2xl p-4">
      <Link href={"/products/" + encodeURIComponent(row.product_slug)} className="text-sm text-ice underline">{row.product_name}</Link>
      <p className="break-words font-semibold">{row.question}</p>
      <Textarea name={"answer-" + row.id} label="پاسخ فروشگاه" rows={3} maxLength={2000}
        value={answers[row.id] ?? row.answer}
        onChange={event => setAnswers(current => ({ ...current, [row.id]: event.target.value }))} />
      <div className="flex flex-wrap gap-2">
        <Button size="sm" loading={busy === row.id} disabled={!!busy || !(answers[row.id] ?? row.answer).trim()}
          onClick={() => moderate(row, "published")}>انتشار پاسخ</Button>
        {row.status !== "hidden" && <Button size="sm" variant="secondary" disabled={!!busy}
          onClick={() => moderate(row, "hidden")}>پنهان کردن</Button>}
      </div>
    </article>)}
    {!!next && <Button size="sm" variant="secondary" loading={busy === "more"} disabled={!!busy} onClick={loadMore}>
      پرسش‌های بیشتر
    </Button>}
    {error && <p role="alert" className="text-sm text-rose">{error}</p>}
    {feedback && <p role="status">{feedback}</p>}
  </section>;
}

function ProductRelationships() {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<ProductOption[]>([]);
  const [selected, setSelected] = useState<ProductOption | null>(null);
  const [groups, setGroups] = useState<Groups>(emptyGroups);
  const [names, setNames] = useState<Record<string, string>>({});
  const [feedback, setFeedback] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy("search");
    setError("");
    setFeedback("");
    try {
      const options = await apiFetch<ProductOption[]>(root + "/products?q=" + encodeURIComponent(query));
      setResults(options);
      setNames(current => ({ ...current, ...Object.fromEntries(options.map(option => [option.id, option.name])) }));
      if (!options.length) setFeedback("محصولی پیدا نشد.");
    } catch (problem) { setError(failure(problem)); }
    finally { setBusy(""); }
  }

  async function load(source: ProductOption) {
    setBusy("load");
    setError("");
    setFeedback("");
    try {
      const saved = await apiFetch<Groups>(root + "/relationships/" + encodeURIComponent(source.id));
      const ids = [...saved.related, ...saved.complementary];
      if (ids.length > 0) {
        const query = new URLSearchParams(ids.map(id => ["ids", id]));
        const options = await apiFetch<ProductOption[]>(root + "/products?" + query);
        setNames(current => ({ ...current, ...Object.fromEntries(options.map(option => [option.id, option.name])) }));
      }
      setSelected(source);
      setGroups(saved);
    } catch (problem) { setError(failure(problem)); }
    finally { setBusy(""); }
  }

  async function save() {
    if (!selected) return;
    setBusy("save");
    setError("");
    setFeedback("");
    try {
      setGroups(await apiFetch<Groups>(root + "/relationships/" + encodeURIComponent(selected.id), {
        method: "PUT", body: JSON.stringify(groups),
      }));
      setFeedback("پیشنهادهای فروشگاه ذخیره شدند.");
    } catch (problem) { setError(failure(problem)); }
    finally { setBusy(""); }
  }

  function add(id: string, kind: keyof Groups) {
    if (groups[kind].length === 6) return;
    setGroups(current => ({ ...current, [kind]: [...current[kind], id] }));
  }

  const assigned = new Set([...groups.related, ...groups.complementary]);
  return <section aria-labelledby="relationships-manager" className="space-y-4">
    <h2 id="relationships-manager" className="font-bold">پیشنهادهای دستی محصول</h2>
    <form onSubmit={search} className="flex flex-wrap items-end gap-3">
      <Input name="experience-product-search" label="نام یا نشانی محصول" maxLength={120} value={query}
        onChange={event => setQuery(event.target.value)} />
      <Button type="submit" size="sm" variant="secondary" loading={busy === "search"} disabled={!!busy}>جست‌وجو</Button>
    </form>
    {selected && <div className="surface space-y-3 rounded-2xl p-4">
      <h3 className="font-semibold">{selected.name}</h3>
      {relationKinds.map(([kind, label]) => <div key={kind}>
        <p className="text-sm font-bold">{label}</p>
        {!groups[kind].length && <p className="text-sm text-ink-muted">فهرست خالی است.</p>}
        <ul className="grid gap-1">
          {groups[kind].map(id => <li key={id} className="flex flex-wrap items-center gap-2">
            <span>{names[id] || id}</span>
            <Button size="sm" variant="ghost" disabled={!!busy} aria-label={"حذف " + (names[id] || id)}
              onClick={() => setGroups(current => ({ ...current, [kind]: current[kind].filter(item => item !== id) }))}>
              حذف
            </Button>
          </li>)}
        </ul>
      </div>)}
      <Button size="sm" loading={busy === "save"} disabled={!!busy} onClick={save}>ذخیره پیشنهادها</Button>
    </div>}
    <ul className="flex list-none flex-col gap-2">
      {results.map(option => <li key={option.id} className="flex flex-wrap items-center gap-2">
        <bdi>{option.name}</bdi>
        {option.id !== selected?.id && <Button size="sm" variant="secondary" disabled={!!busy}
          onClick={() => load(option)}>{selected ? "انتخاب به‌عنوان محصول اصلی" : "انتخاب محصول"}</Button>}
        {selected && selected.id !== option.id && !assigned.has(option.id) && relationKinds.map(([kind, label]) =>
          <Button key={kind} size="sm" variant="ghost" disabled={!!busy || groups[kind].length >= 6}
            onClick={() => add(option.id, kind)}>افزودن {label}</Button>)}
      </li>)}
    </ul>
    {error && <p role="alert" className="text-sm text-rose">{error}</p>}
    {feedback && <p role="status">{feedback}</p>}
  </section>;
}

export function ExperienceManager() {
  return <div className="space-y-8">
    <QuestionQueue />
    <ProductRelationships />
  </div>;
}
