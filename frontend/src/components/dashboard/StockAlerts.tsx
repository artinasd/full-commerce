"use client";

import Link from "next/link";
import { useState } from "react";

import { Button } from "@/components/ui/Button";
import { apiFetch, ApiError } from "@/lib/api";
import { experiencePath, type StockAlert } from "@/lib/experience";
import { date, english } from "@/lib/store";

const statusNames = {
  pending: { fa: "در انتظار موجودی", en: "Waiting for stock" },
  notified: { fa: "اعلان برای ارسال ثبت شد", en: "Notification queued" },
  cancelled: { fa: "لغو شده", en: "Cancelled" },
};

export function StockAlerts({ initial }: { initial: StockAlert[] }) {
  const [rows, setRows] = useState(initial);
  const [more, setMore] = useState(initial.length === 20);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const path = experiencePath + "/stock-alerts";

  async function act(id: string) {
    setBusy(id);
    setError("");
    setStatus("");
    try {
      if (id === "next") {
        const next = await apiFetch<StockAlert[]>(path + "?offset=" + rows.length);
        setRows(current => [...current, ...next.filter(item => !current.some(row => row.id === item.id))]);
        setMore(next.length === 20);
      } else {
        await apiFetch<void>(path + "/" + encodeURIComponent(id), { method: "DELETE" });
        const updated = await apiFetch<StockAlert[]>(path);
        setRows(updated);
        setMore(updated.length === 20);
        setStatus(english ? "Alerts updated." : "فهرست اعلان‌ها به‌روز شد.");
      }
    } catch (problem) {
      setError(problem instanceof ApiError ? problem.message : (english ? "Unable to update alerts." : "به‌روزرسانی اعلان‌ها ناموفق بود."));
    } finally { setBusy(""); }
  }

  return <section aria-labelledby="stock-alert-heading" className="space-y-3">
    <h2 id="stock-alert-heading" className="text-xl font-bold">{english ? "Back-in-stock alerts" : "اعلان‌های موجودی"}</h2>
    {!rows.length && <p>{english ? "There are no stock alerts." : "هنوز اعلان موجودی ثبت نکرده‌اید."}</p>}
    <ul className="grid gap-3 p-0 sm:grid-cols-2">
      {rows.map(row => {
        const query = row.plan_id ? "?plan=" + encodeURIComponent(row.plan_id) : "";
        return <li key={row.id} className="surface list-none rounded-2xl p-4">
          <Link className="font-semibold text-ice underline underline-offset-4" href={"/products/" + encodeURIComponent(row.product_slug) + query}>
            {row.product_name}{row.plan_name ? " · " + row.plan_name : ""}
          </Link>
          <p className="mt-1 text-sm text-ink-muted">
            {statusNames[row.status]?.[english ? "en" : "fa"]} · {date(row.notified_at || row.created_at)}
          </p>
          {row.status === "pending" && <Button size="sm" variant="ghost" loading={busy === row.id}
            disabled={!!busy} onClick={() => act(row.id)}>{english ? "Cancel alert" : "لغو اعلان"}</Button>}
        </li>;
      })}
    </ul>
    {more && <Button size="sm" variant="secondary" loading={busy === "next"} disabled={!!busy} onClick={() => act("next")}>
      {english ? "More alerts" : "اعلان‌های بیشتر"}
    </Button>}
    {error && <p role="alert" className="text-sm text-rose">{error}</p>}
    {status && <p role="status">{status}</p>}
  </section>;
}
