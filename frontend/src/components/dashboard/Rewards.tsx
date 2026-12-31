"use client";

import { useRef, useState, type FormEvent, type ReactNode } from "react";
import Link from "next/link";
import { ArrowLeft, Gift, ShoppingBag, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { apiFetch } from "@/lib/api";
import { formatDateTime, formatToman } from "@/lib/format";
import { toLatinDigits } from "@/lib/iran";
import { asPersianNumber, retentionPath, type RecoveryItems, type RetentionSummary } from "@/lib/retention";

const labels: Record<string, string> = {
  purchase: "امتیاز خرید", referral: "پاداش دعوت دوستان", expired: "انقضای امتیاز",
  reversed: "اصلاح امتیاز پس از بازپرداخت", redeemed: "تبدیل به اعتبار خرید", gift_voucher: "استفاده از بن هدیه",
};
const fieldClass = "min-h-11 w-full rounded-xl border border-[var(--line)] bg-[var(--surface)] p-2 text-start";

function Card({ title, children }: { title: string; children: ReactNode }) {
  return <section className="surface min-w-0 space-y-3 rounded-2xl p-4 sm:p-5">
    <h2 className="text-lg font-bold text-ink">{title}</h2>
    {children}
  </section>;
}

export function Rewards({ initial, recovery, recoveryRequested }: {
  initial: RetentionSummary; recovery: RecoveryItems | null; recoveryRequested: boolean;
}) {
  const [data, setData] = useState(initial);
  const [busy, setBusy] = useState("");
  const pending = useRef(false);
  const [message, setMessage] = useState({ ok: true, text: "" });
  const [email, setEmail] = useState(initial.marketing_email);
  const [sms, setSMS] = useState(initial.marketing_sms);
  const [points, setPoints] = useState("");
  const [gift, setGift] = useState("");
  const [referral, setReferral] = useState("");
  const redeemIntent = useRef<{ points: number; key: string } | null>(null);

  async function submit(event: FormEvent, key: string, value: unknown, method = "POST") {
    event.preventDefault();
    if (pending.current) return false;
    pending.current = true;
    setBusy(key);
    setMessage({ ok: true, text: "" });
    try {
      setData(await apiFetch<RetentionSummary>(`${retentionPath}/${key}`, { method, body: JSON.stringify(value) }));
      setMessage({ ok: true, text: "تغییرات ثبت شد." });
      return true;
    } catch (error) {
      setMessage({ ok: false, text: error instanceof Error ? error.message : "ثبت تغییرات انجام نشد." });
      return false;
    } finally {
      pending.current = false;
      setBusy("");
    }
  }

  async function redeem(event: FormEvent) {
    const count = Number(toLatinDigits(points));
    if (!redeemIntent.current || redeemIntent.current.points !== count) {
      redeemIntent.current = { points: count, key: crypto.randomUUID() };
    }
    if (await submit(event, "redeem", redeemIntent.current)) {
      redeemIntent.current = null;
      setPoints("");
    }
  }

  async function restore() {
    if (!recovery?.items.length || pending.current) return;
    pending.current = true;
    setBusy("restore");
    try {
      const { restoreCart } = await import("@/components/cart/Cart");
      await restoreCart(recovery.items);
    } catch (error) {
      setMessage({ ok: false, text: error instanceof Error ? error.message : "بازیابی سبد انجام نشد." });
    } finally {
      pending.current = false;
      setBusy("");
    }
  }

  const showPoints = data.points_enabled || BigInt(data.available_points) > 0n || BigInt(data.debt_points) > 0n;
  return <div dir="rtl" className="space-y-4">
    <header className="surface rounded-2xl p-5 sm:p-6">
      <div className="flex items-center gap-3"><Sparkles size={24} aria-hidden />
        <h1 className="text-2xl font-bold text-ink">باشگاه مشتریان</h1>
      </div>
      {showPoints && <p className="mt-4 text-ink"><strong className="text-3xl tabular-nums">{asPersianNumber(data.available_points)}</strong> امتیاز قابل استفاده</p>}
      {data.next_expiry && <p className="mt-2 text-sm text-ink-muted">نزدیک‌ترین انقضا {formatDateTime(data.next_expiry)}</p>}
      {BigInt(data.debt_points) > 0n && <p className="mt-2 text-sm text-ink-muted">
        {asPersianNumber(data.debt_points)} امتیاز مصرف‌شده با پاداش خریدهای بعدی تسویه می‌شود.
      </p>}
      {(data.tier || data.next_tier) && <div className="mt-3 space-y-1">
        <p>سطح عضویت <strong>{data.tier?.label ?? "پایه"}</strong></p>
        {data.next_tier && <p className="text-sm text-ink-muted">
          {formatToman((BigInt(data.next_tier.minimum_irr) - BigInt(data.qualifying_spend_irr)).toString())} تومان تا سطح {data.next_tier.label}
        </p>}
      </div>}
    </header>
    {message.text && <p className="surface rounded-xl p-3" role={message.ok ? "status" : "alert"}>{message.text}</p>}

    {recoveryRequested && <Card title="بازیابی سبد خرید">
      {!recovery?.items.length ? <p>کالای قابل بازیابی در این سبد پیدا نشد.</p> : <>
        <ul className="space-y-2">
          {recovery.items.map(item => <li key={item.plan_id} className="break-words">
            <Link href={`/products/${item.slug}?plan=${item.plan_id}`} className="underline underline-offset-4">{item.name}</Link>
            <span className="me-1"> × {asPersianNumber(item.quantity)}</span>
          </li>)}
        </ul>
        {recovery.unavailable > 0 && <p>{asPersianNumber(recovery.unavailable)} واحد در حال حاضر قابل خرید نیست.</p>}
        <Button size="sm" loading={busy === "restore"} disabled={!!busy} onClick={restore}>
          <ShoppingBag size={16} aria-hidden /> افزودن موارد موجود به سبد
        </Button>
      </>}
    </Card>}

    <div className="grid gap-4 xl:grid-cols-2">
      {!!data.credit_irr_per_point && <Card title="اعتبار خرید">
        <p className="text-sm text-ink-muted">هر امتیاز {formatToman(data.credit_irr_per_point)} تومان اعتبار کیف پول دارد.</p>
        <form className="space-y-3" onSubmit={redeem}>
          <label className="block space-y-1">تعداد امتیاز
            <input className={fieldClass} value={points} required inputMode="numeric" pattern="[0-9۰-۹٠-٩]{1,10}"
              onChange={event => setPoints(event.target.value)} />
          </label>
          <Button size="sm" loading={busy === "redeem"} disabled={!!busy || BigInt(data.available_points) === 0n}>تبدیل امتیاز</Button>
        </form>
        <Link href="/dashboard/wallet" className="inline-flex min-h-11 items-center gap-2 underline underline-offset-4">
          کیف پول <ArrowLeft size={16} aria-hidden />
        </Link>
      </Card>}
      {data.gift_vouchers && <Card title="بن هدیه">
        <form className="space-y-3" onSubmit={async event => {
          if (await submit(event, "vouchers/claim", { code: gift.trim() })) setGift("");
        }}>
          <label className="block space-y-1">کد بن هدیه
            <input dir="ltr" className={fieldClass} autoComplete="off" required maxLength={32} minLength={32}
              value={gift} onChange={event => setGift(event.target.value)} />
          </label>
          <Button size="sm" loading={busy === "vouchers/claim"} disabled={!!busy}>
            <Gift size={16} aria-hidden /> افزودن بن به کیف پول
          </Button>
        </form>
      </Card>}
      {data.referral_code && <Card title="دعوت دوستان">
        <p>کد دعوت شما <code dir="ltr" className="select-all">{data.referral_code}</code></p>
        {data.referral_count !== null && <p>{asPersianNumber(data.referral_count)} کد دعوت ثبت شده</p>}
        {!data.referral_joined && <form className="space-y-3" onSubmit={async event => {
          if (await submit(event, "referral", { code: referral.trim() })) setReferral("");
        }}>
          <label className="block space-y-1">کد دعوت دوست، پیش از اولین خرید
            <input dir="ltr" className={fieldClass} autoComplete="off" required minLength={8} maxLength={8}
              value={referral} onChange={event => setReferral(event.target.value)} />
          </label>
          <Button size="sm" loading={busy === "referral"} disabled={!!busy}>ثبت کد دعوت</Button>
        </form>}
      </Card>}
      <Card title="پیام‌های بازاریابی">
        <form className="space-y-2" onSubmit={event => submit(event, "consent", { email, sms }, "PUT")}>
          <label className="flex min-h-11 items-center gap-3">
            <input type="checkbox" checked={email} onChange={event => setEmail(event.target.checked)}
              disabled={!data.email_verified && !email} /> دریافت ایمیل بازاریابی
          </label>
          {data.sms_available && <label className="flex min-h-11 items-center gap-3">
            <input type="checkbox" checked={sms} onChange={event => setSMS(event.target.checked)}
              disabled={!data.phone_verified && !sms} /> دریافت پیامک بازاریابی
          </label>}
          {(!data.email_verified || (data.sms_available && !data.phone_verified)) && <p className="text-sm text-ink-muted">
            برای فعال‌کردن هر روش، اطلاعات تماس آن را در <Link href="/dashboard" className="underline">حساب کاربری</Link> تأیید کنید.
          </p>}
          <Button size="sm" loading={busy === "consent"} disabled={!!busy}>ذخیره ترجیحات</Button>
        </form>
      </Card>
    </div>
    {(showPoints || data.entries.length > 0) && <Card title="تاریخچه پاداش‌ها">
      {data.entries.length === 0 ? <p className="text-ink-muted">هنوز تراکنشی ثبت نشده است.</p> :
        <ul className="divide-y divide-[var(--line)]">
          {data.entries.map(entry => <li key={entry.id} className="flex flex-wrap justify-between gap-2 py-3">
            <div className="space-y-1"><p>{labels[entry.kind] ?? "تغییر موجودی"}</p>
              <time className="text-sm text-ink-muted" dateTime={entry.created_at}>{formatDateTime(entry.created_at)}</time>
            </div>
            <div className="text-end text-sm font-bold tabular-nums">
              {entry.points !== 0 && <p>{asPersianNumber(entry.points)} امتیاز</p>}
              {entry.amount_irr !== 0 && <p>{formatToman(entry.amount_irr)} تومان</p>}
            </div>
          </li>)}
        </ul>}
    </Card>}
  </div>;
}
