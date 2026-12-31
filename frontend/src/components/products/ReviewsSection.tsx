"use client";

import { BadgeCheck, MessageSquarePlus, Star, Trash2, X } from "lucide-react";
import Image from "next/image";
import { useId, useState } from "react";

import { StarRating } from "@/components/products/StarRating";
import { Button } from "@/components/ui/Button";
import { Input, Textarea } from "@/components/ui/Input";
import { useToast } from "@/components/ui/Toast";
import { api, apiFetch, ApiError } from "@/lib/api";
import { EXPERIENCE, reviewPhotoPath } from "@/lib/experience";
import { faDigits, formatDate } from "@/lib/format";
import { enabled, store } from "@/lib/store";
import type { ProductReviews, Review, User } from "@/lib/types";

const pageSize = 20;
const initialFilter = { rating: "", verified: false, photo: false };

export function ReviewsSection({ slug, user, initial }: { slug: string; user: User | null; initial: ProductReviews }) {
  const { toast } = useToast();
  const [data, setData] = useState<ProductReviews>(initial);
  const [formOpen, setFormOpen] = useState(false);
  const [rating, setRating] = useState<number>(initial.my_review?.rating ?? 5);
  const [title, setTitle] = useState(initial.my_review?.title ?? "");
  const [body, setBody] = useState(initial.my_review?.body ?? "");
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const [removePhotos, setRemovePhotos] = useState(false);
  const [filter, setFilter] = useState(initialFilter);
  const [more, setMore] = useState(initial.items.length === pageSize);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const id = useId();
  const enhanced = enabled(EXPERIENCE);

  const { summary, items, my_review: myReview } = data;
  const canWrite = !!user && (!enhanced || data.can_review);
  const maxCount = Math.max(1, summary.count);

  async function refresh(nextFilter = filter, offset = 0) {
    const query = new URLSearchParams({ limit: String(pageSize), offset: String(offset) });
    if (nextFilter.rating) query.set("rating", nextFilter.rating);
    if (nextFilter.verified) query.set("verified", "true");
    if (nextFilter.photo) query.set("with_photo", "true");
    const fresh = await apiFetch<ProductReviews>(`/products/${encodeURIComponent(slug)}/reviews?${query}`);
    setData(current => ({
      ...fresh,
      items: offset ? [...current.items, ...fresh.items.filter(item => !current.items.some(row => row.id === item.id))] : fresh.items,
    }));
    setFilter(nextFilter);
    setMore(fresh.items.length === pageSize);
  }

  async function browse(nextFilter: typeof initialFilter, offset = 0) {
    setBusy(true);
    setError("");
    try {
      await refresh(nextFilter, offset);
    } catch {
      setError("دریافت نظرات ناموفق بود");
    } finally { setBusy(false); }
  }

  function openForm() {
    setRating(myReview?.rating ?? 5);
    setTitle(myReview?.title ?? "");
    setBody(myReview?.body ?? "");
    setFiles([]);
    setRemovePhotos(false);
    setError("");
    setFormOpen(true);
  }

  async function submit() {
    if (rating < 1 || rating > 5) {
      setError("لطفاً امتیاز خود را انتخاب کنید");
      return;
    }
    if (files.length > 3 || files.some(file => file.size > 3 * 1024 * 1024)) {
      setError("حداکثر ۳ عکس با اندازه حداکثر ۳ مگابایت برای هر عکس انتخاب کنید.");
      return;
    }
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const payload = { rating, title: title.trim(), body: body.trim() };
      if (enhanced && (files.length || removePhotos)) {
        const form = new FormData();
        form.set("review", JSON.stringify(payload));
        files.forEach(file => form.append("files", file));
        await apiFetch<Review>(`/products/${encodeURIComponent(slug)}/reviews/with-photos`, { method: "POST", body: form });
      } else {
        await api.submitReview(slug, payload);
      }
      const success = enhanced ? "نظر شما برای بررسی ارسال شد." : myReview ? "نظر شما به‌روزرسانی شد" : "نظر شما ثبت شد";
      if (enhanced) setMessage(success);
      else toast(success, "success");
      setFormOpen(false);
      await refresh().catch(() => setError("برای دیدن وضعیت تازه، صفحه را دوباره بارگیری کنید."));
    } catch (problem) {
      setError(problem instanceof ApiError ? problem.message : "ثبت نظر ناموفق بود");
    } finally {
      setBusy(false);
    }
  }

  async function removeMine() {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api.deleteMyReview(slug);
      if (enhanced) setMessage("نظر شما حذف شد");
      else toast("نظر شما حذف شد", "success");
      setFormOpen(false);
      setConfirmDelete(false);
      setTitle("");
      setBody("");
      setRating(5);
      await refresh().catch(() => setError("برای دیدن وضعیت تازه، صفحه را دوباره بارگیری کنید."));
    } catch (problem) {
      setError(problem instanceof ApiError ? problem.message : "حذف نظر ناموفق بود");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section id="reviews" className="mt-16 scroll-mt-28 border-t border-[var(--separator)] pt-10">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm font-semibold text-ice">تجربه خریداران</p>
          <h2 className="mt-2 text-[length:var(--text-section)] font-extrabold text-ink">نظرات کاربران</h2>
          <p className="mt-3 max-w-[52ch] text-[15px] leading-8 text-ink-muted">
            تجربه خریداران {store.name} را بخوانید.
          </p>
        </div>
        {canWrite ? (
          <Button
            size="sm"
            variant={formOpen ? "ghost" : "primary"}
            onClick={() => (formOpen ? setFormOpen(false) : openForm())}
          >
            {formOpen ? (
              <>
                <X className="size-4" aria-hidden />
                بستن فرم
              </>
            ) : (
              <>
                <MessageSquarePlus className="size-4" aria-hidden />
                {myReview ? "ویرایش نظر شما" : "نوشتن نظر"}
              </>
            )}
          </Button>
        ) : user ? (
          <p className="text-sm text-ink-muted">ثبت نظر برای خریداران تأییدشده امکان‌پذیر است.</p>
        ) : (
          <Button href={`/login?next=/products/${encodeURIComponent(slug)}`} size="sm" variant="secondary">
            ورود برای ثبت نظر
          </Button>
        )}
      </div>

      {enhanced && myReview?.status === "pending" && <p className="mt-4 text-sm text-ink-muted">نظر شما در انتظار بررسی است.</p>}
      {enhanced && !canWrite && myReview && <Button className="mt-3" size="sm" variant="ghost" loading={busy}
        onClick={() => confirmDelete ? removeMine() : setConfirmDelete(true)}>
        {confirmDelete ? "تأیید حذف نظر" : "حذف نظر من"}
      </Button>}
      {message && <p className="mt-4" role="status">{message}</p>}
      {error && <p className="mt-4 text-rose" role="alert">{error}</p>}

      {formOpen && canWrite ? (
        <div className="surface mt-6 rounded-[28px] p-5 sm:p-6">
          <fieldset className="mt-2 flex flex-wrap items-center gap-1">
            <legend className="text-[15px] font-semibold text-ink">امتیاز شما به این محصول</legend>
            {[1, 2, 3, 4, 5].map((star) => (
              <label key={star} className="relative grid size-11 cursor-pointer place-items-center rounded-full hover:bg-[var(--surface-2)] has-focus-visible:outline-2 has-focus-visible:outline-[var(--accent)]">
                <input type="radio" name={id + "-rating"} value={star} aria-label={`${faDigits(star)} ستاره`}
                  className="sr-only min-h-0! w-px!" checked={rating === star} onChange={() => setRating(star)} />
                <Star
                  className={`size-6 transition-colors duration-150 ${
                    star <= rating ? "fill-amber text-amber" : "text-ink-faint/50"
                  }`}
                  strokeWidth={1.8}
                  aria-hidden
                />
              </label>
            ))}
            <span className="tabular ms-2 text-sm text-ink-muted">{faDigits(rating)} از ۵</span>
          </fieldset>

          <div className="mt-4 grid gap-4">
            <Input
              label="عنوان نظر (اختیاری)"
              name="review-title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              maxLength={120}
              placeholder="مثلاً: تحویل سریع و بدون مشکل"
            />
            <Textarea
              label="متن نظر"
              name="review-body"
              value={body}
              onChange={(e) => setBody(e.target.value)}
              maxLength={2000}
              rows={4}
              placeholder="تجربه خود از خرید و استفاده از این محصول را بنویسید…"
            />
            {enhanced && <div className="space-y-2">
              <Input type="file" name="review-photos" label="عکس‌های نظر (اختیاری)"
                hint="تا ۳ عکس و حداکثر ۳ مگابایت برای هر عکس. انتخاب عکس تازه، عکس‌های قبلی را جایگزین می‌کند."
                accept="image/jpeg,image/png,image/webp,image/avif" multiple
                onChange={event => setFiles(Array.from(event.currentTarget.files ?? []))} />
              {!!myReview?.photo_ids.length && <label className="flex! min-h-11 items-center gap-2 text-sm">
                <input type="checkbox" className="min-h-0! w-auto!" checked={removePhotos} onChange={event => setRemovePhotos(event.target.checked)} />
                حذف عکس‌های قبلی
              </label>}
            </div>}
          </div>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <Button onClick={submit} loading={busy} size="sm">
              {myReview ? "ذخیره تغییرات" : "ثبت نظر"}
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setFormOpen(false)}>
              انصراف
            </Button>
            {myReview ? (
              confirmDelete ? (
                <span className="inline-flex items-center gap-2 rounded-full bg-rose/10 px-3 py-1.5 text-xs text-rose">
                  مطمئنی؟
                  <button type="button" onClick={removeMine} disabled={busy} className="font-bold underline">
                    حذف شود
                  </button>
                  <button type="button" onClick={() => setConfirmDelete(false)} className="font-medium text-ink-muted">
                    انصراف
                  </button>
                </span>
              ) : (
                <Button variant="danger" size="sm" onClick={() => setConfirmDelete(true)}>
                  <Trash2 className="size-4" aria-hidden />
                  حذف نظر من
                </Button>
              )
            ) : null}
          </div>
        </div>
      ) : null}

      <div className="mt-8 grid gap-8 lg:grid-cols-[0.8fr_1.2fr] lg:gap-12">
        <div className="glass h-fit rounded-[28px] p-6">
          <div className="flex items-end gap-4">
            <p className="tabular text-[length:var(--text-display-s)] font-extrabold leading-none text-ink">
              {summary.count > 0 ? faDigits(summary.average.toFixed(1)) : "—"}
            </p>
            <div className="pb-1">
              <StarRating value={summary.average} size={16} />
              <p className="mt-1 text-sm text-ink-muted">
                {summary.count > 0 ? `از ${faDigits(summary.count)} نظر کاربران` : "هنوز نظری ثبت نشده"}
              </p>
            </div>
          </div>

          <div className="mt-6 space-y-2">
            {[5, 4, 3, 2, 1].map((star) => {
              const count = summary.distribution[String(star)] ?? 0;
              const width = summary.count > 0 ? Math.round((count / maxCount) * 100) : 0;
              return (
                <div key={star} className="flex items-center gap-3 text-sm">
                  <span className="tabular w-14 shrink-0 text-ink-muted">{faDigits(star)} ستاره</span>
                  <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-[var(--surface-2)]">
                    <div className="h-full rounded-full bg-amber" style={{ width: `${width}%` }} />
                  </div>
                  <span className="tabular w-6 shrink-0 text-left text-ink-faint">{faDigits(count)}</span>
                </div>
              );
            })}
          </div>
        </div>

        <div>
          {enhanced && <fieldset className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2" disabled={busy}>
            <legend className="mb-1 text-sm font-semibold">فیلتر نظرات</legend>
            <label className="flex! min-h-11 items-center gap-2 text-sm">امتیاز
              <select className="rounded-lg border border-[var(--separator)] bg-[var(--surface-2)] px-2 py-2"
                value={filter.rating} onChange={event => browse({ ...filter, rating: event.target.value })}>
                <option value="">همه</option>
                {[5, 4, 3, 2, 1].map(star => <option key={star} value={star}>{faDigits(star)} ستاره</option>)}
              </select>
            </label>
            <label className="flex! min-h-11 items-center gap-2 text-sm">
              <input type="checkbox" className="min-h-0! w-auto!" checked={filter.verified} onChange={event => browse({ ...filter, verified: event.target.checked })} />
              خرید تأییدشده
            </label>
            <label className="flex! min-h-11 items-center gap-2 text-sm">
              <input type="checkbox" className="min-h-0! w-auto!" checked={filter.photo} onChange={event => browse({ ...filter, photo: event.target.checked })} />
              دارای عکس
            </label>
          </fieldset>}
          {items.length === 0 ? (
            <div className="surface rounded-[28px] p-8">
              <p className="text-[15px] text-ink-muted">{summary.count > 0 ? "نظری با این فیلتر پیدا نشد." : "هنوز نظری برای این محصول منتشر نشده است."}</p>
              {canWrite && summary.count === 0 ? (
                <button
                  type="button"
                  onClick={openForm}
                  className="mt-2 inline-flex h-11 items-center text-[15px] font-semibold text-ice"
                >
                  اولین نظر را شما بنویسید
                </button>
              ) : null}
            </div>
          ) : (
            <div className="space-y-3">
              {items.map((review) => (
                <article key={review.id} className="surface rounded-[24px] p-5">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-3">
                      <span className="grid size-10 place-items-center rounded-full bg-[linear-gradient(145deg,#3aa0ff,#5856d6)] text-sm font-bold text-white">
                        {review.user_name.slice(0, 1)}
                      </span>
                      <div>
                        <p className="flex flex-wrap items-center gap-2 text-[15px] font-semibold text-ink">
                          {review.user_name}
                          {myReview?.id === review.id ? (
                            <span className="rounded-full bg-ice/12 px-2 py-0.5 text-[11px] font-bold text-ice">
                              نظر شما
                            </span>
                          ) : null}
                        </p>
                        <p className="mt-0.5 text-xs text-ink-faint">{formatDate(review.created_at)}</p>
                      </div>
                    </div>
                    <div className="flex flex-col items-end gap-1">
                      <StarRating value={review.rating} size={14} />
                      {review.is_verified ? (
                        <span className="inline-flex items-center gap-1 text-xs text-mint">
                          <BadgeCheck className="size-3.5" aria-hidden />
                          خریدار تأییدشده
                        </span>
                      ) : null}
                    </div>
                  </div>
                  {review.title ? <h3 className="mt-4 text-base font-bold text-ink">{review.title}</h3> : null}
                  {review.body ? (
                    <p className="mt-2 max-w-[65ch] whitespace-pre-line text-[15px] leading-8 text-ink-muted">
                      {review.body}
                    </p>
                  ) : null}
                  {enhanced && <ReviewMedia review={review} />}
                </article>
              ))}
            </div>
          )}
          {more && <Button size="sm" variant="secondary" className="mt-4" loading={busy} onClick={() => browse(filter, items.length)}>
            نظرات بیشتر
          </Button>}
        </div>
      </div>
    </section>
  );
}

export function ReviewMedia({ review }: { review: Review }) {
  return <>
    {!!review.photo_ids.length && <div className="mt-3 flex flex-wrap gap-2">
      {review.photo_ids.map((photo, index) => {
        const src = reviewPhotoPath(review.product_slug, photo);
        const label = `عکس ${faDigits(index + 1)} نظر ${review.user_name}`;
        return <a key={photo} aria-label={label} href={src}>
          <Image unoptimized src={src} width={120} height={120} alt={label}
            className="aspect-square rounded-xl object-cover" />
        </a>;
      })}
    </div>}
    {review.merchant_response && <div className="mt-4 rounded-xl bg-[var(--surface-2)] p-3">
      <p className="text-sm font-bold text-ink">پاسخ فروشگاه</p>
      <p className="mt-1 whitespace-pre-wrap break-words leading-7 text-ink-muted">{review.merchant_response}</p>
    </div>}
  </>;
}
