"use client";

import { useState } from "react";
import { CheckCircle2, MapPin, Package, Search, Truck } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { toLatinDigits } from "@/lib/iran";

type TrackingResult = {
  tracking_number: string;
  carrier_code: string;
  carrier_label: string;
  status: string;
  status_label: string;
  destination_city: string;
  destination_province: string;
  estimate_label: string | null;
  events: { at: string; status: string; location: string; description: string }[];
  shipped_at: string | null;
  delivered_at: string | null;
};

const STEPS = [
  { key: "created", label: "ثبت مرسوله" },
  { key: "picked_up", label: "تحویل به حامل" },
  { key: "in_transit", label: "در حال ارسال" },
  { key: "out_for_delivery", label: "در مسیر تحویل" },
  { key: "delivered", label: "تحویل‌شده" },
];

export default function TrackPage() {
  const [trackingNumber, setTrackingNumber] = useState("");
  const [verifier, setVerifier] = useState("");
  const [result, setResult] = useState<TrackingResult | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setResult(null);
    setLoading(true);
    try {
      const data = await apiFetch<TrackingResult>("/shipments/track", {
        method: "POST",
        body: JSON.stringify({
          tracking_number: toLatinDigits(trackingNumber.trim()),
          phone_or_postal: toLatinDigits(verifier.trim()),
        }),
      });
      setResult(data);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 404
          ? "مرسوله‌ای با این کد رهگیری و مشخصات پیدا نشد."
          : err instanceof Error
            ? err.message
            : "خطا در استعلام وضعیت مرسوله",
      );
    } finally {
      setLoading(false);
    }
  }

  const activeIdx = result ? STEPS.findIndex((s) => s.key === result.status) : -1;

  return (
    <section className="mx-auto max-w-2xl px-4 py-12">
      <div className="rounded-2xl border border-black/10 bg-white/90 p-6 shadow-sm dark:border-white/10 dark:bg-slate-900/90">
        <div className="flex items-center gap-3">
          <span className="grid size-11 place-items-center rounded-xl bg-emerald-600/10 text-emerald-700 dark:text-emerald-300">
            <Truck className="size-6" aria-hidden />
          </span>
          <div>
            <h1 className="text-xl font-extrabold">پیگیری مرسوله</h1>
            <p className="text-sm opacity-75">کد رهگیری و شماره موبایل یا کد پستی گیرنده را وارد کنید.</p>
          </div>
        </div>

        <form onSubmit={onSubmit} className="mt-6 grid gap-4 sm:grid-cols-2">
          <label className="grid gap-1.5 text-sm font-medium">
            کد رهگیری
            <input
              required
              dir="ltr"
              className="rounded-lg border border-black/15 bg-transparent px-3 py-2 text-left font-mono"
              placeholder="MNL-20261230-..."
              value={trackingNumber}
              onChange={(e) => setTrackingNumber(e.target.value)}
            />
          </label>
          <label className="grid gap-1.5 text-sm font-medium">
            شماره موبایل یا کد پستی
            <input
              required
              dir="ltr"
              className="rounded-lg border border-black/15 bg-transparent px-3 py-2 text-left font-mono"
              placeholder="09123456789"
              value={verifier}
              onChange={(e) => setVerifier(e.target.value)}
            />
          </label>
          <button
            type="submit"
            disabled={loading}
            className="sm:col-span-2 inline-flex items-center justify-center gap-2 rounded-xl bg-slate-900 px-4 py-2.5 text-sm font-bold text-white disabled:opacity-60 dark:bg-white dark:text-slate-900"
          >
            <Search className="size-4" aria-hidden />
            {loading ? "در حال بررسی..." : "استعلام وضعیت مرسوله"}
          </button>
        </form>

        {error && (
          <p role="alert" className="mt-4 rounded-xl bg-rose-500/10 px-4 py-3 text-sm text-rose-700 dark:text-rose-300">
            {error}
          </p>
        )}

        {result && (
          <section className="mt-8 space-y-5 border-t border-black/10 pt-6 dark:border-white/10">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="text-xs opacity-70">{result.carrier_label}</p>
                <strong className="font-mono text-base" dir="ltr">
                  {result.tracking_number}
                </strong>
              </div>
              <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/15 px-3 py-1 text-xs font-bold text-emerald-700 dark:text-emerald-300">
                <CheckCircle2 className="size-3.5" aria-hidden />
                {result.status_label}
              </span>
            </div>

            {(result.destination_province || result.destination_city) && (
              <p className="inline-flex items-center gap-1.5 text-sm opacity-80">
                <MapPin className="size-4" aria-hidden />
                مقصد: {result.destination_province}، {result.destination_city}
                {result.estimate_label ? ` · تخمین: ${result.estimate_label}` : ""}
              </p>
            )}

            <ol className="grid grid-cols-2 gap-1.5 text-center text-[11px] sm:grid-cols-5">
              {STEPS.map((step, i) => {
                const done = activeIdx >= i;
                return (
                  <li
                    key={step.key}
                    className={`rounded-lg px-1 py-2 font-medium ${
                      done
                        ? "bg-emerald-600 text-white"
                        : "bg-black/5 text-slate-600 dark:bg-white/10 dark:text-slate-300"
                    }`}
                  >
                    {step.label}
                  </li>
                );
              })}
            </ol>

            <div className="space-y-3">
              <h2 className="inline-flex items-center gap-1.5 text-sm font-bold">
                <Package className="size-4" aria-hidden />
                تاریخچه رویدادها
              </h2>
              {result.events.length === 0 ? (
                <p className="text-sm opacity-70">هنوز رویدادی ثبت نشده است.</p>
              ) : (
                <ul className="space-y-2">
                  {[...result.events].reverse().map((ev, i) => (
                    <li
                      key={i}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-black/10 px-3 py-2 text-sm dark:border-white/10"
                    >
                      <div>
                        <p className="font-medium">{ev.description}</p>
                        {ev.location && <small className="opacity-70">{ev.location}</small>}
                      </div>
                      <small className="opacity-70">{formatDateTime(ev.at)}</small>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        )}
      </div>
    </section>
  );
}
