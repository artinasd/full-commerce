"use client";

import { useRef, useState, type FormEvent } from "react";
import { Gift, Save, Trash2 } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { normalizeIranPhoneInput, toLatinDigits } from "@/lib/iran";
import { asPersianNumber, type RetentionRules, type Tier } from "@/lib/retention";
import { Field, Loading } from "./MerchantUI";
import { usePeople } from "./PeopleUI";

type Voucher = {
  id: string; label: string; amount_irr: number; recipient_id: string; expires_at: string;
  created_at: string; claimed_at: string | null; revoked_at: string | null;
};
type Settings = {
  settings: RetentionRules; revision: number; wallet: boolean; finance: boolean; vouchers: Voucher[];
};
const path = "/admin/retention";
const maxMoney = Number.MAX_SAFE_INTEGER;

const pointFields = [
  ["spend_step_irr", "مبلغ پایه برای کسب امتیاز (ریال)", 1_000, maxMoney],
  ["points_per_step", "امتیاز به‌ازای مبلغ پایه", 1, 1_000],
  ["expiry_days", "اعتبار هر پاداش (روز)", 1, 1_825],
  ["referral_points", "امتیاز دعوت پس از خرید اول (صفر برای غیرفعال)", 0, 100_000],
] as const;

export function RetentionManager() {
  const { data, failure } = usePeople<Settings>(path);
  return failure || (data ? <RetentionEditor initial={data} /> : <Loading />);
}

function RetentionEditor({ initial }: { initial: Settings }) {
  const [revision, setRevision] = useState(initial.revision);
  const [rules, setRules] = useState(initial.settings);
  const [voucherEnabled, setVoucherEnabled] = useState(initial.settings.gift_vouchers);
  const [vouchers, setVouchers] = useState(initial.vouchers);
  const [giftCode, setGiftCode] = useState("");
  const [target, setTarget] = useState<Voucher | null>(null);
  const [busy, setBusy] = useState("");
  const pending = useRef(false);
  const [message, setMessage] = useState({ ok: true, text: "" });
  const tierKey = useRef(initial.settings.tiers.length);
  const [tierKeys, setTierKeys] = useState(initial.settings.tiers.map((_, index) => index));

  function set<K extends keyof RetentionRules>(key: K, value: RetentionRules[K]) {
    setRules(previous => ({ ...previous, [key]: value }));
  }

  function changeTier(index: number, patch: Partial<Tier>) {
    setRules(previous => ({ ...previous, tiers: previous.tiers.map((tier, i) => i === index ? { ...tier, ...patch } : tier) }));
  }

  function addTier() {
    const key = tierKey.current++;
    setTierKeys(keys => [...keys, key]);
    setRules(previous => ({ ...previous, tiers: [...previous.tiers, {
      label: "", minimum_irr: (previous.tiers.at(-1)?.minimum_irr ?? 0) + 1_000_000, multiplier_bps: 10_000,
    }] }));
  }

  function removeTier(index: number) {
    setTierKeys(keys => keys.filter((_, n) => n !== index));
    setRules(previous => ({ ...previous, tiers: previous.tiers.filter((_, n) => n !== index) }));
  }

  async function run(key: string, operation: () => Promise<void>, success: string) {
    if (pending.current) return;
    pending.current = true;
    setBusy(key);
    setMessage({ ok: true, text: "" });
    try {
      await operation();
      setMessage({ ok: true, text: success });
    } catch (error) {
      setMessage({ ok: false, text: error instanceof Error ? error.message : "ثبت تغییرات انجام نشد." });
    } finally {
      pending.current = false;
      setBusy("");
    }
  }

  function saveSettings(event: FormEvent) {
    event.preventDefault();
    return run("settings", async () => {
      const saved = await apiFetch<Pick<Settings, "revision" | "settings">>(path, {
        method: "PUT", body: JSON.stringify({ revision, settings: rules }),
      });
      setRevision(saved.revision);
      setRules(saved.settings);
      setVoucherEnabled(saved.settings.gift_vouchers);
    }, "تنظیمات باشگاه مشتریان ذخیره شد.");
  }

  function issue(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const provided = toLatinDigits(String(values.get("recipient") ?? "").trim());
    const recipient = /^[\d+()\s.-]+$/.test(provided) ? normalizeIranPhoneInput(provided) : provided;
    return run("gift", async () => {
      const result = await apiFetch<{ voucher: Voucher; code: string }>(`${path}/vouchers`, {
        method: "POST", body: JSON.stringify({ label: values.get("label"), recipient,
          amount_irr: Number(values.get("amount")), valid_days: Number(values.get("days")) }),
      });
      setGiftCode(result.code);
      setVouchers(items => [result.voucher, ...items].slice(0, 50));
      form.reset();
    }, "بن هدیه صادر شد.");
  }

  function revoke() {
    if (!target) return;
    return run("revoke", async () => {
      const result = await apiFetch<Voucher>(`${path}/vouchers/${target.id}/revoke`, { method: "POST" });
      setVouchers(items => items.map(item => item.id === result.id ? result : item));
      setTarget(null);
    }, "بن هدیه باطل شد.");
  }

  return <div dir="rtl" className="m-stack">
    <h1>باشگاه مشتریان</h1>
    {message.text && <p className="m-card" role={message.ok ? "status" : "alert"}>{message.text}</p>}
    <form className="m-stack" onSubmit={saveSettings}>
      <section className="m-card m-stack" aria-labelledby="retention-points">
        <h2 id="retention-points">امتیازها و دعوت دوستان</h2>
        <label className="m-row">
          <input type="checkbox" checked={rules.points_enabled} onChange={event => set("points_enabled", event.target.checked)} />
          فعال‌کردن پاداش خرید
        </label>
        <div className="m-grid">
          {pointFields.map(([name, label, min, max]) => <Field label={label} key={name}>
            <input type="number" inputMode="numeric" dir="ltr" min={min} max={max} required value={rules[name]}
              onChange={event => set(name, Number(event.target.value))} />
          </Field>)}
        </div>
        {initial.wallet && initial.finance && <div className="m-grid">
          <Field label="ارزش هر امتیاز در کیف پول (ریال، صفر برای غیرفعال)">
            <input type="number" inputMode="numeric" dir="ltr" min={0} max={maxMoney} required value={rules.credit_irr_per_point}
              onChange={event => set("credit_irr_per_point", Number(event.target.value))} />
          </Field>
          <label className="m-row"><input type="checkbox" checked={rules.gift_vouchers}
            onChange={event => set("gift_vouchers", event.target.checked)} />فعال‌کردن بن هدیه</label>
        </div>}
      </section>
      <section className="m-card m-stack" aria-labelledby="retention-tiers">
        <h2 id="retention-tiers">سطح‌های عضویت</h2>
        <p>سطح‌ها را از کمترین مبلغ به بیشترین ثبت کنید. سطح مشتری با مبلغ کالاهای خریداری‌شده که بازپرداخت نشده‌اند محاسبه می‌شود.</p>
        {rules.tiers.map((tier, index) => <fieldset className="m-grid" key={tierKeys[index]}>
          <legend>سطح {asPersianNumber(index + 1)}</legend>
          <Field label="نام سطح"><input value={tier.label} maxLength={50} required
            onChange={event => changeTier(index, { label: event.target.value })} /></Field>
          <Field label="آستانه خرید (ریال)"><input type="number" inputMode="numeric" dir="ltr" min={1} max={maxMoney} required
            value={tier.minimum_irr} onChange={event => changeTier(index, { minimum_irr: Number(event.target.value) })} /></Field>
          <Field label="امتیاز نسبت به نرخ پایه (درصد)"><input type="number" inputMode="decimal" dir="ltr" min={100} max={500}
            step={0.01} required value={tier.multiplier_bps / 100}
            onChange={event => changeTier(index, { multiplier_bps: Math.round(Number(event.target.value) * 100) })} /></Field>
          <button type="button" className="m-row" onClick={() => removeTier(index)}>
            <Trash2 size={16} aria-hidden /> حذف سطح
          </button>
        </fieldset>)}
        <button type="button" className="justify-self-start" disabled={rules.tiers.length >= 10} onClick={addTier}>افزودن سطح</button>
      </section>
      <section className="m-card m-stack" aria-labelledby="retention-automation">
        <h2 id="retention-automation">پیام‌های بازاریابی</h2>
        <p>پیام‌ها پس از رضایت مشتری و تأیید اطلاعات تماس ارسال می‌شوند. متن و کانال‌ها در قسمت اعلان‌ها قابل تنظیم هستند.</p>
        <div className="m-grid">
          <Field label="یادآوری سبد ناتمام (ساعت، صفر برای غیرفعال)">
            <input type="number" inputMode="numeric" dir="ltr" min={0} max={168} value={rules.recovery_hours} required
              onChange={event => set("recovery_hours", Number(event.target.value))} />
          </Field>
          <Field label="دعوت پس از آخرین خرید (روز، صفر برای غیرفعال)">
            <input type="number" inputMode="numeric" dir="ltr" min={0} max={365} value={rules.reengagement_days} required
              onChange={event => set("reengagement_days", Number(event.target.value))} />
          </Field>
          <Field label="برچسب مشتری برای دعوت به خرید دوباره">
            <input value={rules.reengagement_tag} maxLength={60}
              onChange={event => set("reengagement_tag", event.target.value)} />
          </Field>
        </div>
      </section>
      <div className="m-row"><button className="m-primary" disabled={!!busy} aria-busy={busy === "settings"}>
        <Save size={16} aria-hidden /> ذخیره تنظیمات
      </button></div>
    </form>
    {initial.wallet && initial.finance && (voucherEnabled || vouchers.length > 0) &&
      <section className="m-card m-stack" aria-labelledby="retention-vouchers">
        <h2 id="retention-vouchers">بن‌های هدیه</h2>
        {voucherEnabled && <form className="m-grid" onSubmit={issue}>
          <Field label="عنوان بن"><input name="label" minLength={1} maxLength={80} required /></Field>
          <Field label="شناسه مشتری، ایمیل یا موبایل تأییدشده"><input name="recipient" dir="ltr" minLength={3}
            maxLength={255} required /></Field>
          <Field label="مبلغ بن (ریال)"><input name="amount" type="number" inputMode="numeric" dir="ltr" min={1} max={maxMoney} required /></Field>
          <Field label="اعتبار بن (روز)"><input name="days" type="number" inputMode="numeric" dir="ltr" min={1}
            max={730} defaultValue={30} required /></Field>
          <button type="submit" disabled={!!busy} aria-busy={busy === "gift"}><Gift size={16} aria-hidden /> صدور بن</button>
        </form>}
        {giftCode && <div role="status" className="m-stack">
          <p>کد بن را برای مشتری نگه دارید. این کد فقط هنگام صدور نمایش داده می‌شود.</p>
          <code dir="ltr" className="select-all break-all text-start">{giftCode}</code>
        </div>}
        {!vouchers.length ? <p>بن هدیه‌ای صادر نشده است.</p> : <ul className="divide-y divide-[var(--line)]">
          {vouchers.map(voucher => <li className="m-between py-3" key={voucher.id}>
            <div className="min-w-0 space-y-1">
              <strong className="break-words">{voucher.label}</strong>
              <p>{asPersianNumber(voucher.amount_irr)} ریال · {voucher.claimed_at ? "استفاده شده" : voucher.revoked_at ? "باطل شده" : `اعتبار تا ${formatDateTime(voucher.expires_at)}`}</p>
              <span className="break-all text-sm">مشتری <bdi>{voucher.recipient_id}</bdi></span>
            </div>
            {!voucher.claimed_at && !voucher.revoked_at && <button type="button" disabled={!!busy} onClick={() => setTarget(voucher)}>ابطال بن</button>}
          </li>)}
        </ul>}
        {target && <div className="m-row" role="group" aria-label="تأیید ابطال بن هدیه">
          <span>بن «{target.label}» باطل شود؟</span>
          <button type="button" className="m-primary" disabled={!!busy} onClick={revoke}>تأیید ابطال</button>
          <button type="button" disabled={!!busy} onClick={() => setTarget(null)}>انصراف</button>
        </div>}
      </section>}
  </div>;
}
