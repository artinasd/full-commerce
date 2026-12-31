"use client";

import { Activity, BellRing, Eye, MailCheck, RefreshCw, RotateCcw, Save } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { Button } from "@/components/ui/Button";
import { StatusPill } from "@/components/ui/StatusPill";
import { useToast } from "@/components/ui/Toast";
import { api, apiFetch, ApiError } from "@/lib/api";
import { faDigits, formatDateTime } from "@/lib/format";
import type { AdminNotification } from "@/lib/types";

type Filter = "all" | "pending" | "sent" | "failed";

type Health = {
  email: { configured: boolean; tls: boolean; host_set: boolean };
  sms: { provider: string; enabled?: boolean; configured?: boolean; mode: string; ok?: boolean; credit?: unknown; message?: string };
  queue: { pending: number; sent_24h: number; failed_24h: number };
};

type TemplateItem = {
  event_kind: string;
  label_fa: string;
  category: string;
  marketing: boolean;
  variables: { name: string; label_fa: string }[];
  enabled: boolean;
  channels: Record<string, boolean>;
  sms_template: string;
  email_subject: string;
  email_body: string;
  customized: boolean;
};

type PreviewResult = { sms: string; email_subject: string; email_text: string };

const filters: { id: Filter; label: string }[] = [
  { id: "all", label: "همه" },
  { id: "pending", label: "در انتظار" },
  { id: "sent", label: "ارسال‌شده" },
  { id: "failed", label: "ناموفق" },
];

const kindLabels: Record<string, string> = {
  welcome_registered: "خوش‌آمدگویی ثبت‌نام",
  staff_invite: "دعوت همکار",
  shipping_update: "وضعیت ارسال",
  password_reset: "بازیابی رمز عبور",
  email_verify: "تأیید ایمیل",
  back_in_stock: "شارژ موجودی",
  order_placed: "ثبت سفارش جدید",
  order_paid: "پرداخت سفارش",
  payment_failed: "پرداخت ناموفق",
  order_preparing: "شروع آماده‌سازی",
  shipment_dispatched: "ارسال مرسوله",
  shipment_delivered: "تحویل سفارش",
  delivery_failed: "عدم تحویل",
  order_cancelled: "لغو سفارش",
  return_update: "به‌روزرسانی مرجوعی",
  refund_issued: "ثبت بازپرداخت",
  ops_alert: "هشدار عملیاتی",
  abandoned_checkout_reminder: "یادآوری سبد ناتمام",
  customer_reengagement: "دعوت به خرید دوباره",
  renewal_reminder: "یادآوری تمدید",
  renewal_confirmed: "تمدید اشتراک",
  replacement_requested: "درخواست تعویض",
  support_reply: "پاسخ پشتیبانی",
  escalation: "ارجاع به ادمین",
  admin_new_order: "سفارش جدید (ادمین)",
};

const statusTone: Record<string, string> = { pending: "amber", sent: "mint", failed: "rose", skipped: "muted" };
const statusLabel: Record<string, string> = { pending: "در انتظار", sent: "ارسال‌شده", failed: "ناموفق", skipped: "ردشده" };

export function NotificationsManager({ failed = false }: { failed?: boolean }) {
  const { toast } = useToast();
  const [tab, setTab] = useState<"history" | "templates">("history");
  const [items, setItems] = useState<AdminNotification[]>([]);
  const [filter, setFilter] = useState<Filter>(failed ? "failed" : "all");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [templates, setTemplates] = useState<TemplateItem[]>([]);
  const [editing, setEditing] = useState<TemplateItem | null>(null);
  const [preview, setPreview] = useState<PreviewResult | null>(null);

  const load = useCallback(
    async (current: Filter) => {
      setLoading(true);
      try {
        const [list, h] = await Promise.all([
          api.adminNotifications(current === "all" ? undefined : current),
          apiFetch<Health>("/admin/notifications/health").catch(() => null),
        ]);
        setItems(list);
        if (h) setHealth(h);
      } catch (error) {
        toast(error instanceof ApiError ? error.message : "بارگذاری اعلان‌ها ناموفق بود", "error");
      } finally {
        setLoading(false);
      }
    },
    [toast],
  );

  const loadTemplates = useCallback(async () => {
    try {
      const res = await apiFetch<{ items: TemplateItem[] }>("/admin/notifications/templates");
      setTemplates(res.items);
      if (res.items.length && !editing) setEditing(res.items[0]);
    } catch (error) {
      toast(error instanceof Error ? error.message : "بارگذاری قالب‌ها ناموفق بود", "error");
    }
  }, [editing, toast]);

  useEffect(() => {
    void load(filter);
  }, [filter, load]);

  useEffect(() => {
    if (tab === "templates") void loadTemplates();
  }, [tab, loadTemplates]);

  async function retry(id: string) {
    setBusy(id);
    try {
      await api.adminRetryNotification(id);
      toast("اعلان برای ارسال مجدد در صف قرار گرفت", "success");
      await load(filter);
    } catch (error) {
      toast(error instanceof ApiError ? error.message : "تلاش مجدد ناموفق بود", "error");
    } finally {
      setBusy(null);
    }
  }

  async function retryAll() {
    setBusy("all");
    try {
      const res = await apiFetch<{ retried: number }>("/admin/notifications/retry-failed", { method: "POST" });
      toast(`${faDigits(res.retried)} اعلان در صف ارسال مجدد قرار گرفت`, "success");
      await load(filter);
    } catch {
      toast("بازیابی دسته‌جمعی ناموفق بود", "error");
    } finally {
      setBusy(null);
    }
  }

  async function saveTemplate() {
    if (!editing) return;
    setBusy("save-tpl");
    try {
      await apiFetch(`/admin/notifications/templates/${editing.event_kind}`, {
        method: "PUT",
        body: JSON.stringify({
          enabled: editing.enabled,
          channels: editing.channels,
          sms_template: editing.sms_template,
          email_subject: editing.email_subject,
          email_body: editing.email_body,
        }),
      });
      toast("قالب و کانال‌های ارسال ذخیره شد", "success");
      await loadTemplates();
    } catch (error) {
      toast(error instanceof Error ? error.message : "خطا در ذخیره قالب", "error");
    } finally {
      setBusy(null);
    }
  }

  async function runPreview() {
    if (!editing) return;
    setBusy("preview");
    try {
      const res = await apiFetch<PreviewResult>("/admin/notifications/templates/preview", {
        method: "POST",
        body: JSON.stringify({
          event_kind: editing.event_kind,
          sms_template: editing.sms_template,
          email_subject: editing.email_subject,
          email_body: editing.email_body,
        }),
      });
      setPreview(res);
    } catch (error) {
      toast(error instanceof Error ? error.message : "پیش‌نمایش ناموفق بود", "error");
    } finally {
      setBusy(null);
    }
  }

  async function resetTemplate() {
    if (!editing) return;
    try {
      await apiFetch(`/admin/notifications/templates/${editing.event_kind}`, { method: "DELETE" });
      toast("قالب به حالت پیش‌فرض بازگشت", "success");
      setEditing(null);
      setPreview(null);
      await loadTemplates();
    } catch {
      toast("بازنشانی قالب ناموفق بود", "error");
    }
  }

  return (
    <div className="space-y-4">
      {health && (
        <div className="glass grid gap-3 rounded-[18px] p-4 sm:grid-cols-3">
          <div className="text-sm">
            <strong className="inline-flex items-center gap-1.5">
              <MailCheck className="size-4 text-ice" aria-hidden />
              ایمیل (SMTP)
            </strong>
            <p className="mt-1 text-xs text-ink-muted">
              {health.email.configured ? "پیکربندی شده" : "پیکربندی نشده"}
              {health.email.configured ? (health.email.tls ? " · TLS فعال" : " · بدون TLS") : ""}
            </p>
          </div>
          <div className="text-sm">
            <strong className="inline-flex items-center gap-1.5">
              <Activity className="size-4 text-mint" aria-hidden />
              پیامک (SMS)
            </strong>
            <p className="mt-1 text-xs text-ink-muted">
              {health.sms.provider} · {health.sms.mode === "mock" ? "آزمایشی" : health.sms.mode === "live" ? "زنده" : "غیرفعال"}
            </p>
          </div>
          <div className="text-sm">
            <strong>صف ۲۴ ساعت اخیر</strong>
            <p className="mt-1 text-xs text-ink-muted">
              ارسال‌شده: {faDigits(health.queue.sent_24h)} · در صف: {faDigits(health.queue.pending)} · ناموفق:{" "}
              {faDigits(health.queue.failed_24h)}
            </p>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="glass flex gap-1 rounded-[18px] p-1">
          <button
            type="button"
            onClick={() => setTab("history")}
            className={`rounded-[14px] px-3 py-1.5 text-sm ${tab === "history" ? "bg-ice/10 text-ice font-bold" : "text-ink-muted"}`}
          >
            تاریخچه ارسال
          </button>
          <button
            type="button"
            onClick={() => setTab("templates")}
            className={`rounded-[14px] px-3 py-1.5 text-sm ${tab === "templates" ? "bg-ice/10 text-ice font-bold" : "text-ink-muted"}`}
          >
            قالب‌ها و کانال‌ها
          </button>
        </div>
      </div>

      {tab === "templates" ? (
        <div className="grid gap-4 lg:grid-cols-[260px_1fr]">
          <div className="glass max-h-[540px] space-y-1 overflow-auto rounded-[18px] p-2">
            {templates.map((tpl) => (
              <button
                key={tpl.event_kind}
                type="button"
                onClick={() => {
                  setEditing(tpl);
                  setPreview(null);
                }}
                className={`flex w-full items-center justify-between rounded-xl px-3 py-2 text-start text-xs ${
                  editing?.event_kind === tpl.event_kind ? "bg-ice/12 font-bold text-ice" : "hover:bg-black/5"
                }`}
              >
                <span>{tpl.label_fa}</span>
                {tpl.customized && <span className="size-2 rounded-full bg-amber-500" aria-label="سفارشی‌شده" />}
              </button>
            ))}
          </div>

          {editing && (
            <div className="glass space-y-4 rounded-[18px] p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-base font-bold">{editing.label_fa}</h3>
                  {editing.marketing && (
                    <small className="text-amber-700">رویداد بازاریابی: رضایت مشتری پیش از ارسال بررسی می‌شود.</small>
                  )}
                </div>
                <label className="inline-flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={editing.enabled}
                    onChange={(e) => setEditing({ ...editing, enabled: e.target.checked })}
                  />
                  فعال
                </label>
              </div>

              <div className="flex flex-wrap gap-4 text-sm">
                {[
                  ["sms", "پیامک"],
                  ["email", "ایمیل"],
                  ["inbox", "صندوق کاربری"],
                  ["telegram", "تلگرام"],
                ].map(([ch, label]) => (
                  <label key={ch} className="inline-flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={!!editing.channels[ch]}
                      onChange={(e) =>
                        setEditing({ ...editing, channels: { ...editing.channels, [ch]: e.target.checked } })
                      }
                    />
                    {label}
                  </label>
                ))}
              </div>

              <div className="flex flex-wrap gap-1.5 text-xs">
                <span className="opacity-70">متغیرهای مجاز:</span>
                {editing.variables.map((v) => (
                  <button
                    key={v.name}
                    type="button"
                    className="rounded-full border border-black/15 px-2 py-0.5 font-mono"
                    title={v.label_fa}
                    onClick={() => setEditing({ ...editing, sms_template: `${editing.sms_template} {{${v.name}}}` })}
                  >
                    {`{{${v.name}}}`}
                  </button>
                ))}
              </div>

              <label className="grid gap-1 text-sm">
                متن پیامک
                <textarea
                  rows={2}
                  className="rounded-lg border border-black/15 bg-transparent p-2 text-sm"
                  value={editing.sms_template}
                  onChange={(e) => setEditing({ ...editing, sms_template: e.target.value })}
                />
              </label>

              <label className="grid gap-1 text-sm">
                موضوع ایمیل
                <input
                  className="rounded-lg border border-black/15 bg-transparent px-3 py-1.5 text-sm"
                  value={editing.email_subject}
                  onChange={(e) => setEditing({ ...editing, email_subject: e.target.value })}
                />
              </label>

              <label className="grid gap-1 text-sm">
                متن ایمیل
                <textarea
                  rows={4}
                  className="rounded-lg border border-black/15 bg-transparent p-2 text-sm"
                  value={editing.email_body}
                  onChange={(e) => setEditing({ ...editing, email_body: e.target.value })}
                />
              </label>

              <div className="flex flex-wrap gap-2">
                <Button size="sm" onClick={saveTemplate} loading={busy === "save-tpl"}>
                  <Save className="size-3.5" aria-hidden />
                  ذخیره قالب
                </Button>
                <Button size="sm" variant="secondary" onClick={runPreview} loading={busy === "preview"}>
                  <Eye className="size-3.5" aria-hidden />
                  پیش‌نمایش زنده
                </Button>
                {editing.customized && (
                  <Button size="sm" variant="secondary" onClick={resetTemplate}>
                    بازگشت به پیش‌فرض
                  </Button>
                )}
              </div>

              {preview && (
                <div className="space-y-2 rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-3 text-xs">
                  <div>
                    <strong>پیش‌نمایش پیامک:</strong>
                    <p className="mt-1">{preview.sms}</p>
                  </div>
                  <div>
                    <strong>پیش‌نمایش ایمیل ({preview.email_subject}):</strong>
                    <p className="mt-1 whitespace-pre-line">{preview.email_text}</p>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="flex items-center gap-2 text-base font-bold text-ink">
                <BellRing className="size-4 text-ice" aria-hidden />
                اعلان‌ها (پیامک، ایمیل و تلگرام)
              </h2>
              <p className="mt-1.5 text-[13px] text-ink-muted">{faDigits(items.length)} اعلان در این فیلتر</p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <div className="glass flex gap-1 rounded-[18px] p-1">
                {filters.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setFilter(item.id)}
                    aria-pressed={filter === item.id}
                    className={`inline-flex min-h-11 cursor-pointer items-center rounded-[18px] px-3 py-1.5 text-[13px] transition-colors sm:min-h-9 ${
                      filter === item.id ? "bg-ice/10 text-ice" : "text-ink-muted hover:bg-surface-soft hover:text-ink"
                    }`}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
              {filter === "failed" && items.length > 0 && (
                <Button variant="secondary" size="sm" onClick={retryAll} loading={busy === "all"}>
                  <RotateCcw className="size-3.5" aria-hidden />
                  تلاش مجدد همه
                </Button>
              )}
              <Button variant="secondary" size="sm" onClick={() => load(filter)} loading={loading}>
                <RefreshCw className="size-3.5" aria-hidden />
                به‌روزرسانی
              </Button>
            </div>
          </div>

          {loading ? (
            <div className="glass rounded-[18px] p-8 text-center text-sm text-ink-muted">در حال بارگذاری…</div>
          ) : items.length === 0 ? (
            <div className="glass rounded-[18px] p-8 text-center text-sm text-ink-muted">اعلانی در این فیلتر نیست.</div>
          ) : (
            <div className="space-y-2.5">
              {items.map((item) => (
                <div
                  key={item.id}
                  className="glass flex flex-col gap-3 rounded-[18px] p-4 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-medium text-ink">{kindLabels[item.kind] ?? item.kind}</span>
                      <StatusPill tone={statusTone[item.status] ?? "muted"}>
                        {statusLabel[item.status] ?? item.status}
                      </StatusPill>
                      {item.email ? (
                        <span className="ltr-isolate text-xs text-ink-muted" dir="ltr">
                          {item.email}
                        </span>
                      ) : null}
                      {item.telegram_id ? (
                        <span className="tabular text-xs text-ink-faint">تلگرام: {faDigits(item.telegram_id)}</span>
                      ) : null}
                    </div>
                    <p className="mt-1.5 line-clamp-1 text-xs text-ink-faint">
                      {typeof item.payload?.product_name === "string" ? `${item.payload.product_name}، ` : ""}
                      {typeof item.payload?.subject === "string" ? item.payload.subject : ""}
                      {typeof item.payload?.message === "string" ? item.payload.message : ""}
                    </p>
                    <p className="mt-1 text-xs text-ink-faint">
                      ایجاد: {formatDateTime(item.created_at)}
                      {item.sent_at ? `، ارسال: ${formatDateTime(item.sent_at)}` : ""}
                    </p>
                  </div>
                  {item.status !== "sent" &&
                  !["password_reset", "email_verify", "staff_invite", "shipping_update"].includes(item.kind) ? (
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => retry(item.id)}
                      loading={busy === item.id}
                      className="shrink-0"
                    >
                      <RotateCcw className="size-3.5" aria-hidden />
                      تلاش مجدد
                    </Button>
                  ) : null}
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
