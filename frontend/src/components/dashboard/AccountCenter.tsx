"use client";

import { useEffect, useState } from "react";
import { Check, Mail, MapPin, ShieldCheck, Smartphone, Star, Trash2 } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import { IranLocationPicker } from "@/components/ui/IranLocationPicker";
import { formatIranAddress, toLatinDigits } from "@/lib/iran";
import { store } from "@/lib/store";

type SavedAddress = {
  id: string;
  is_default?: boolean;
  postal_verification_status?: string;
  address: {
    label?: string;
    name: string;
    phone: string;
    email?: string | null;
    national_id?: string;
    country?: string;
    region: string;
    city: string;
    street: string;
    building_number?: string;
    unit?: string;
    floor?: string;
    postal: string;
    delivery_instructions?: string;
  };
};

type AccountUser = {
  id: string;
  email: string | null;
  phone?: string | null;
  phone_verified?: boolean;
  email_verified?: boolean;
  marketing_email_opt_in?: boolean;
  marketing_sms_opt_in?: boolean;
  is_admin?: boolean;
};

const EMPTY_ADDR = {
  label: "",
  name: "",
  phone: "",
  email: "",
  region: "تهران",
  city: "تهران",
  street: "",
  building_number: "",
  unit: "",
  postal: "",
  delivery_instructions: "",
};

export function AccountCenter({ user, smsEnabled }: { user: AccountUser; smsEnabled: boolean }) {
  const physicalEnabled = store.commerce.fulfillments.includes("physical");
  const [addresses, setAddresses] = useState<SavedAddress[]>([]);
  const [form, setForm] = useState(EMPTY_ADDR);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [postalMsg, setPostalMsg] = useState("");
  const [addrMsg, setAddrMsg] = useState("");
  const [busy, setBusy] = useState(false);

  // Mobile linking
  const [phoneInput, setPhoneInput] = useState(user.phone || "");
  const [otpCode, setOtpCode] = useState("");
  const [otpSent, setOtpSent] = useState(false);
  const [devCode, setDevCode] = useState<string | null>(null);
  const [phoneMsg, setPhoneMsg] = useState("");
  const [phoneVerified, setPhoneVerified] = useState(!!user.phone_verified);

  // Email linking
  const [emailInput, setEmailInput] = useState(user.email || "");
  const [emailPass, setEmailPass] = useState("");
  const [emailMsg, setEmailMsg] = useState("");

  // Marketing preferences
  const [mktEmail, setMktEmail] = useState(user.marketing_email_opt_in ?? false);
  const [mktSms, setMktSms] = useState(user.marketing_sms_opt_in ?? false);
  const [prefMsg, setPrefMsg] = useState("");
  // Privacy / sessions / account deletion
  const [privacyMsg, setPrivacyMsg] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deletePass, setDeletePass] = useState("");
  const [deleteConfirm, setDeleteConfirm] = useState("");
  const [deleteBusy, setDeleteBusy] = useState(false);

  useEffect(() => {
    if (!physicalEnabled) return;
    apiFetch<SavedAddress[]>("/account/addresses")
      .then(setAddresses)
      .catch(() => {});
  }, [physicalEnabled]);

  async function saveAddress(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setAddrMsg("");
    try {
      const payload = {
        ...form,
        country: "IR",
        phone: toLatinDigits(form.phone.trim()),
        postal: toLatinDigits(form.postal.trim()),
        email: form.email.trim() || undefined,
      };
      const result = await apiFetch<SavedAddress[]>(
        editingId ? `/account/addresses/${editingId}` : "/account/addresses",
        { method: editingId ? "PUT" : "POST", body: JSON.stringify(payload) },
      );
      setAddresses(result);
      setForm(EMPTY_ADDR);
      setEditingId(null);
      setAddrMsg("نشانی با موفقیت ذخیره شد.");
    } catch (err) {
      setAddrMsg(err instanceof ApiError ? err.message : "خطا در ذخیره نشانی");
    } finally {
      setBusy(false);
    }
  }

  async function verifyPostal() {
    setPostalMsg("");
    try {
      const res = await apiFetch<{ message: string; verification_status: string }>(
        "/locations/postal/verify",
        {
          method: "POST",
          body: JSON.stringify({
            postal: toLatinDigits(form.postal.trim()),
            province: form.region,
            city: form.city,
          }),
        },
      );
      setPostalMsg(res.message);
    } catch {
      setPostalMsg("استعلام کد پستی ناموفق بود.");
    }
  }

  async function sendPhoneOtp() {
    setPhoneMsg("");
    try {
      const res = await apiFetch<{ dev_code?: string | null }>("/auth/account/phone/request", {
        method: "POST",
        body: JSON.stringify({ phone: toLatinDigits(phoneInput.trim()) }),
      });
      setOtpSent(true);
      setDevCode(res.dev_code || null);
      setPhoneMsg("کد تأیید پیامکی ارسال شد.");
    } catch (err) {
      setPhoneMsg(err instanceof Error ? err.message : "خطا در ارسال کد");
    }
  }

  async function confirmPhoneOtp() {
    setPhoneMsg("");
    try {
      await apiFetch("/auth/account/phone/verify", {
        method: "POST",
        body: JSON.stringify({
          phone: toLatinDigits(phoneInput.trim()),
          code: toLatinDigits(otpCode.trim()),
        }),
      });
      setPhoneVerified(true);
      setOtpSent(false);
      setOtpCode("");
      setPhoneMsg("شماره موبایل شما با موفقیت تأیید و متصل شد.");
    } catch (err) {
      setPhoneMsg(err instanceof Error ? err.message : "کد نامعتبر است");
    }
  }

  async function linkEmailSubmit(e: React.FormEvent) {
    e.preventDefault();
    setEmailMsg("");
    try {
      await apiFetch("/auth/account/email", {
        method: "POST",
        body: JSON.stringify({ email: emailInput.trim(), password: emailPass }),
      });
      setEmailPass("");
      setEmailMsg("ایمیل و رمز عبور با موفقیت ثبت شد.");
    } catch (err) {
      setEmailMsg(err instanceof Error ? err.message : "خطا در ثبت ایمیل");
    }
  }

  async function savePrefs(nextEmail: boolean, nextSms: boolean) {
    setMktEmail(nextEmail);
    setMktSms(nextSms);
    setPrefMsg("");
    try {
      await apiFetch("/auth/preferences", {
        method: "PATCH",
        body: JSON.stringify({
          marketing_email_opt_in: nextEmail,
          marketing_sms_opt_in: nextSms,
        }),
      });
      setPrefMsg("تنظیمات اعلان‌ها ذخیره شد.");
    } catch {
      setPrefMsg("خطا در ذخیره تنظیمات");
    }
  }

  return (
    <div className="mt-8 space-y-6" dir="rtl">
      <section className="rounded-2xl border border-black/10 bg-white/80 p-5 dark:border-white/10 dark:bg-slate-900/60">
        <h2 className="inline-flex items-center gap-2 text-base font-bold">
          <ShieldCheck className="size-5 text-emerald-600" aria-hidden />
          امنیت و راه‌های ارتباطی حساب
        </h2>
        <div className="mt-4 grid gap-4 md:grid-cols-2">
          {smsEnabled && (
            <div className="space-y-2 rounded-xl border border-black/10 p-4 dark:border-white/10">
              <div className="flex items-center justify-between">
                <strong className="inline-flex items-center gap-1.5 text-sm">
                  <Smartphone className="size-4" aria-hidden />
                  شماره موبایل
                </strong>
                {phoneVerified && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-xs font-bold text-emerald-700 dark:text-emerald-300">
                    <Check className="size-3" aria-hidden />
                    تأییدشده
                  </span>
                )}
              </div>
              <div className="flex gap-2">
                <input
                  dir="ltr"
                  aria-label="شماره موبایل"
                  className="flex-1 rounded-lg border border-black/15 bg-transparent px-3 py-1.5 text-left font-mono text-sm"
                  placeholder="09123456789"
                  value={phoneInput}
                  onChange={(e) => setPhoneInput(e.target.value)}
                />
                <button
                  type="button"
                  className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-bold text-white dark:bg-white dark:text-slate-900"
                  onClick={sendPhoneOtp}
                >
                  ارسال کد
                </button>
              </div>
              {otpSent && (
                <div className="space-y-2">
                  {devCode && <small className="block text-emerald-700">کد آزمایشی: {devCode}</small>}
                  <div className="flex gap-2">
                    <input
                      dir="ltr"
                      aria-label="کد تأیید پیامکی"
                      className="flex-1 rounded-lg border border-black/15 bg-transparent px-3 py-1.5 text-center font-mono text-sm"
                      placeholder="کد ۶ رقمی"
                      value={otpCode}
                      onChange={(e) => setOtpCode(e.target.value)}
                    />
                    <button
                      type="button"
                      className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white"
                      onClick={confirmPhoneOtp}
                    >
                      تأیید
                    </button>
                  </div>
                </div>
              )}
              {phoneMsg && <p className="text-xs opacity-80">{phoneMsg}</p>}
            </div>
          )}

          {!user.email && (
            <form onSubmit={linkEmailSubmit} className="space-y-2 rounded-xl border border-black/10 p-4 dark:border-white/10">
              <strong className="inline-flex items-center gap-1.5 text-sm">
                <Mail className="size-4" aria-hidden />
                اتصال ایمیل و رمز عبور
              </strong>
              <input
                type="email"
                required
                dir="ltr"
                aria-label="نشانی ایمیل"
                className="w-full rounded-lg border border-black/15 bg-transparent px-3 py-1.5 text-left text-sm"
                placeholder="you@example.com"
                value={emailInput}
                onChange={(e) => setEmailInput(e.target.value)}
              />
              <input
                type="password"
                required
                minLength={8}
                dir="ltr"
                aria-label="رمز عبور جدید"
                className="w-full rounded-lg border border-black/15 bg-transparent px-3 py-1.5 text-left text-sm"
                placeholder="رمز عبور (حداقل ۸ کاراکتر)"
                value={emailPass}
                onChange={(e) => setEmailPass(e.target.value)}
              />
              <button
                type="submit"
                className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-bold text-white dark:bg-white dark:text-slate-900"
              >
                ثبت ایمیل
              </button>
              {emailMsg && <p className="text-xs opacity-80">{emailMsg}</p>}
            </form>
          )}
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-6 border-t border-black/10 pt-4 text-sm dark:border-white/10">
          <label className="inline-flex items-center gap-2">
            <input
              type="checkbox"
              checked={mktEmail}
              onChange={(e) => void savePrefs(e.target.checked, mktSms)}
            />
            دریافت ایمیل‌های یادآوری و تخفیف
          </label>
          <label className="inline-flex items-center gap-2">
            <input
              type="checkbox"
              checked={mktSms}
              onChange={(e) => void savePrefs(mktEmail, e.target.checked)}
            />
            دریافت پیامک‌های اطلاع‌رسانی و یادآوری
          </label>
          {prefMsg && <small className="text-emerald-700">{prefMsg}</small>}
        </div>
      </section>

      {physicalEnabled && (
        <section className="rounded-2xl border border-black/10 bg-white/80 p-5 dark:border-white/10 dark:bg-slate-900/60">
          <h2 className="inline-flex items-center gap-2 text-base font-bold">
            <MapPin className="size-5 text-emerald-600" aria-hidden />
            دفترچه نشانی‌ها
          </h2>

          {addresses.length > 0 && (
            <div className="mt-4 grid gap-3 sm:grid-cols-2">
              {addresses.map((item) => (
                <article
                  key={item.id}
                  className="flex flex-col justify-between rounded-xl border border-black/10 p-3.5 text-sm dark:border-white/10"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <strong>{item.address.label || item.address.name}</strong>
                      {item.is_default && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] font-bold text-amber-700 dark:text-amber-300">
                          <Star className="size-3" aria-hidden />
                          پیش‌فرض
                        </span>
                      )}
                    </div>
                    <p className="mt-1 opacity-80">{formatIranAddress(item.address)}</p>
                    <small className="block opacity-65" dir="ltr">
                      {item.address.phone}
                    </small>
                  </div>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {!item.is_default && (
                      <button
                        type="button"
                        className="rounded border border-black/15 px-2 py-1 text-xs"
                        onClick={async () => {
                          setAddresses(
                            await apiFetch<SavedAddress[]>(`/account/addresses/${item.id}/default`, {
                              method: "POST",
                            }),
                          );
                        }}
                      >
                        انتخاب به‌عنوان پیش‌فرض
                      </button>
                    )}
                    <button
                      type="button"
                      className="rounded border border-black/15 px-2 py-1 text-xs"
                      onClick={() => {
                        setEditingId(item.id);
                        setForm({
                          label: item.address.label || "",
                          name: item.address.name,
                          phone: item.address.phone,
                          email: item.address.email || "",
                          region: item.address.region,
                          city: item.address.city,
                          street: item.address.street,
                          building_number: item.address.building_number || "",
                          unit: item.address.unit || "",
                          postal: item.address.postal,
                          delivery_instructions: item.address.delivery_instructions || "",
                        });
                      }}
                    >
                      ویرایش
                    </button>
                    <button
                      type="button"
                      className="inline-flex items-center gap-1 rounded border border-rose-500/30 px-2 py-1 text-xs text-rose-700"
                      onClick={async () => {
                        setAddresses(
                          await apiFetch<SavedAddress[]>(`/account/addresses/${item.id}`, {
                            method: "DELETE",
                          }),
                        );
                      }}
                    >
                      <Trash2 className="size-3" aria-hidden />
                      حذف
                    </button>
                  </div>
                </article>
              ))}
            </div>
          )}

          <form onSubmit={saveAddress} className="mt-5 grid gap-3 sm:grid-cols-2">
            <label className="grid gap-1 text-xs font-medium">
              عنوان نشانی (مثلاً خانه، محل کار)
              <input
                className="rounded-lg border border-black/15 bg-transparent px-3 py-1.5 text-sm"
                value={form.label}
                onChange={(e) => setForm({ ...form, label: e.target.value })}
              />
            </label>
            <label className="grid gap-1 text-xs font-medium">
              نام و نام خانوادگی گیرنده
              <input
                required
                minLength={2}
                className="rounded-lg border border-black/15 bg-transparent px-3 py-1.5 text-sm"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            </label>
            <label className="grid gap-1 text-xs font-medium">
              شماره موبایل گیرنده
              <input
                required
                dir="ltr"
                className="rounded-lg border border-black/15 bg-transparent px-3 py-1.5 text-left font-mono text-sm"
                placeholder="09123456789"
                value={form.phone}
                onChange={(e) => setForm({ ...form, phone: e.target.value })}
              />
            </label>
            <label className="grid gap-1 text-xs font-medium">
              کد پستی ۱۰ رقمی
              <div className="flex gap-1.5">
                <input
                  required
                  dir="ltr"
                  className="flex-1 rounded-lg border border-black/15 bg-transparent px-3 py-1.5 text-left font-mono text-sm"
                  placeholder="1476685461"
                  value={form.postal}
                  onChange={(e) => setForm({ ...form, postal: e.target.value })}
                />
                <button
                  type="button"
                  className="rounded-lg border border-black/15 px-2.5 text-xs"
                  onClick={verifyPostal}
                >
                  استعلام
                </button>
              </div>
              {postalMsg && <small className="opacity-75">{postalMsg}</small>}
            </label>

            <IranLocationPicker
              province={form.region}
              city={form.city}
              onProvinceChange={(v) => setForm((f) => ({ ...f, region: v }))}
              onCityChange={(v) => setForm((f) => ({ ...f, city: v }))}
            />

            <label className="grid gap-1 text-xs font-medium sm:col-span-2">
              نشانی کامل (خیابان و کوچه)
              <input
                required
                minLength={3}
                className="rounded-lg border border-black/15 bg-transparent px-3 py-1.5 text-sm"
                value={form.street}
                onChange={(e) => setForm({ ...form, street: e.target.value })}
              />
            </label>
            <label className="grid gap-1 text-xs font-medium">
              پلاک
              <input
                className="rounded-lg border border-black/15 bg-transparent px-3 py-1.5 text-sm"
                value={form.building_number}
                onChange={(e) => setForm({ ...form, building_number: e.target.value })}
              />
            </label>
            <label className="grid gap-1 text-xs font-medium">
              واحد
              <input
                className="rounded-lg border border-black/15 bg-transparent px-3 py-1.5 text-sm"
                value={form.unit}
                onChange={(e) => setForm({ ...form, unit: e.target.value })}
              />
            </label>
            <label className="grid gap-1 text-xs font-medium sm:col-span-2">
              توضیحات تحویل (اختیاری)
              <input
                className="rounded-lg border border-black/15 bg-transparent px-3 py-1.5 text-sm"
                value={form.delivery_instructions}
                onChange={(e) => setForm({ ...form, delivery_instructions: e.target.value })}
              />
            </label>
            <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
              <button
                type="submit"
                disabled={busy}
                className="rounded-xl bg-slate-900 px-4 py-2 text-xs font-bold text-white dark:bg-white dark:text-slate-900"
              >
                {editingId ? "ذخیره تغییرات نشانی" : "افزودن به دفترچه نشانی"}
              </button>
              {editingId && (
                <button
                  type="button"
                  className="rounded-xl border border-black/15 px-3 py-2 text-xs"
                  onClick={() => {
                    setEditingId(null);
                    setForm(EMPTY_ADDR);
                  }}
                >
                  انصراف
                </button>
              )}
              {addrMsg && <small role="status">{addrMsg}</small>}
            </div>
          </form>
        </section>
      )}

      <section className="rounded-2xl border border-black/10 bg-white/80 p-5 dark:border-white/10 dark:bg-slate-900/60">
        <h2 className="text-base font-bold">حریم خصوصی و نشست‌های فعال</h2>
        <p className="mt-1 text-xs opacity-75">
          می‌توانید نسخهٔ اطلاعات شخصی خود را دانلود کنید، از همهٔ دستگاه‌ها خارج شوید یا درخواست حذف حساب ثبت کنید.
        </p>
        <div className="mt-4 flex flex-wrap gap-3">
          <button
            type="button"
            className="rounded-xl border border-black/15 px-3 py-2 text-xs font-medium hover:bg-black/5 dark:border-white/15"
            onClick={async () => {
              setPrivacyMsg("");
              try {
                const data = await apiFetch<Record<string, unknown>>("/account/export");
                const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
                const url = URL.createObjectURL(blob);
                const a = document.createElement("a");
                a.href = url;
                a.download = "my-account-data.json";
                a.click();
                URL.revokeObjectURL(url);
                setPrivacyMsg("فایل اطلاعات حساب شما آماده شد.");
              } catch (err) {
                setPrivacyMsg(err instanceof ApiError ? err.message : "خطا در دریافت اطلاعات");
              }
            }}
          >
            دانلود اطلاعات حساب (JSON)
          </button>
          <button
            type="button"
            className="rounded-xl border border-black/15 px-3 py-2 text-xs font-medium hover:bg-black/5 dark:border-white/15"
            onClick={async () => {
              setPrivacyMsg("");
              try {
                await apiFetch("/auth/logout-all", { method: "POST" });
                await fetch("/api/auth/logout", { method: "POST" });
                window.location.assign("/login");
              } catch (err) {
                setPrivacyMsg(err instanceof ApiError ? err.message : "خطا در خروج از همه دستگاه‌ها");
              }
            }}
          >
            خروج از همهٔ دستگاه‌ها
          </button>
          {!user.is_admin && (
            <button
              type="button"
              className="rounded-xl border border-rose-500/40 px-3 py-2 text-xs font-medium text-rose-700 hover:bg-rose-500/10 dark:text-rose-300"
              onClick={() => setDeleteOpen((v) => !v)}
            >
              حذف حساب کاربری
            </button>
          )}
        </div>
        {deleteOpen && !user.is_admin && (
          <form
            className="mt-4 space-y-3 rounded-xl border border-rose-500/30 bg-rose-500/5 p-4 text-xs"
            onSubmit={async (e) => {
              e.preventDefault();
              setDeleteBusy(true);
              setPrivacyMsg("");
              try {
                await apiFetch("/account/delete", {
                  method: "POST",
                  body: JSON.stringify({
                    confirm_phrase: deleteConfirm.trim(),
                    ...(deletePass ? { password: deletePass } : {}),
                  }),
                });
                await fetch("/api/auth/logout", { method: "POST" });
                window.location.assign("/");
              } catch (err) {
                setPrivacyMsg(err instanceof ApiError ? err.message : "حذف حساب انجام نشد");
              } finally {
                setDeleteBusy(false);
              }
            }}
          >
            <p className="leading-6">
              با حذف حساب، اطلاعات شخصی، نشانی‌ها و سبد خرید شما پاک می‌شود. سوابق مالی و فاکتورها فقط برای تکالیف حسابداری نگهداری می‌شوند.
            </p>
            <label className="grid gap-1 font-medium">
              برای تأیید عبارت <span className="font-mono">DELETE</span> را وارد کنید:
              <input
                dir="ltr"
                required
                className="rounded-lg border border-black/20 bg-transparent px-3 py-1.5 text-left font-mono"
                value={deleteConfirm}
                onChange={(e) => setDeleteConfirm(e.target.value)}
                placeholder="DELETE"
              />
            </label>
            <label className="grid gap-1 font-medium">
              رمز عبور فعلی (در صورت داشتن رمز عبور):
              <input
                type="password"
                dir="ltr"
                className="rounded-lg border border-black/20 bg-transparent px-3 py-1.5 text-left"
                value={deletePass}
                onChange={(e) => setDeletePass(e.target.value)}
              />
            </label>
            <div className="flex gap-2">
              <button
                type="submit"
                disabled={deleteBusy || deleteConfirm.trim() !== "DELETE"}
                className="rounded-lg bg-rose-600 px-3 py-1.5 font-bold text-white disabled:opacity-50"
              >
                {deleteBusy ? "در حال حذف…" : "تأیید و حذف نهایی حساب"}
              </button>
              <button
                type="button"
                className="rounded-lg border border-black/15 px-3 py-1.5"
                onClick={() => setDeleteOpen(false)}
              >
                انصراف
              </button>
            </div>
          </form>
        )}
        {privacyMsg && <p role="status" className="mt-2 text-xs">{privacyMsg}</p>}
      </section>
    </div>
  );
}
